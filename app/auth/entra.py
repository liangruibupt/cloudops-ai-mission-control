from functools import lru_cache
from urllib.parse import urlsplit

import jwt
from jwt import PyJWKClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.persistence.models import Role, Tenant, User


@lru_cache(maxsize=16)
def jwks_client(url: str) -> PyJWKClient:
    return PyJWKClient(url, cache_jwk_set=True, lifespan=300, timeout=5)


def validate_token(token: str, settings: Settings) -> tuple[int, str, Role | None]:
    if not settings.entra_issuer or not settings.entra_audience or not settings.entra_jwks_url:
        raise ValueError("Entra authentication is not configured")
    jwks_url = urlsplit(settings.entra_jwks_url)
    if jwks_url.scheme != "https" or not jwks_url.hostname or jwks_url.username:
        raise ValueError("Entra JWKS must use HTTPS")
    try:
        key = jwks_client(settings.entra_jwks_url).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token, key.key, algorithms=["RS256"], issuer=settings.entra_issuer,
            audience=settings.entra_audience,
            options={"require": ["exp", "iss", "aud", "tid", "oid"]},
        )
    except (jwt.PyJWTError, ValueError, OSError) as exc:
        raise ValueError("Invalid Entra token") from exc
    tid, oid = claims.get("tid"), claims.get("oid")
    if not isinstance(tid, str) or not isinstance(oid, str) or not 0 < len(oid) <= 255:
        raise ValueError("Invalid Entra identity")
    tenant_id = settings.entra_tenant_map.get(tid)
    if type(tenant_id) is not int or tenant_id <= 0:
        raise ValueError("Unknown Entra tenant")
    roles = claims.get("roles", [])
    if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
        roles = []
    role = next((role for claim, role in (
        (settings.entra_approval_admin_role, Role.admin),
        (settings.entra_cloud_admin_role, Role.operator),
        (settings.entra_reader_role, Role.viewer),
    ) if claim in roles), None)
    return tenant_id, oid, role


def provision_user(session: Session, tenant_id: int, oid: str, role: Role | None) -> User | None:
    if session.get(Tenant, tenant_id) is None:
        raise ValueError("Unknown local tenant")
    user = session.scalar(select(User).where(User.tenant_id == tenant_id, User.external_id == oid))
    if user is None and role is not None:
        try:
            with session.begin_nested():
                user = User(tenant_id=tenant_id, external_id=oid, role=role)
                session.add(user)
                session.flush()
        except IntegrityError:
            user = session.scalar(
                select(User).where(User.tenant_id == tenant_id, User.external_id == oid)
            )
            if user is None:
                raise
    if user is not None:
        user.auth_disabled = role is None
        if role is not None:
            user.role = role
        session.commit()
        session.refresh(user)
    return user
