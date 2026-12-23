import ipaddress
import json
import logging
import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dev import verify_dev_token
from app.auth.entra import provision_user, validate_token
from app.auth.permissions import PERMISSIONS
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.rate_limit import enforce_rate_limit
from app.persistence.models import Role, User
from app.persistence.session import get_session


class Principal(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    tenant_id: int
    role: Role


_bearer = HTTPBearer(auto_error=False)
_role_rank = {Role.viewer: 0, Role.operator: 1, Role.admin: 2}
_logger = logging.getLogger("app.security")


def _request_info(request: Request) -> tuple[str | None, str | None]:
    try:
        ip = str(ipaddress.ip_address(request.client.host)) if request.client else None
    except ValueError:
        ip = None
    try:
        request_id = str(uuid.UUID(request.headers.get("x-request-id", "")))
    except ValueError:
        request_id = None
    return ip, request_id


def _security_failure(request: Request, reason: str) -> None:
    ip, request_id = _request_info(request)
    _logger.warning(json.dumps({
        "event": "auth.failure", "reason": reason, "client_ip": ip, "request_id": request_id,
    }))


def get_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    request: Request,
) -> Principal:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        _security_failure(request, "missing_credentials")
        raise unauthorized
    try:
        if settings.auth_mode == "entra":
            tenant_id, oid, role = validate_token(credentials.credentials, settings)
            user = provision_user(session, tenant_id, oid, role)
            ip, request_id = _request_info(request)
            if role is None:
                record_audit(session, tenant_id=tenant_id,
                             actor_user_id=user.id if user else None,
                             event_type="auth.failure", action="authenticate", outcome="denied",
                             details={"auth": "entra", "reason": "missing_role",
                                      "request_id": request_id}, ip=ip)
                raise HTTPException(status_code=403, detail="Insufficient role")
        else:
            user_id = verify_dev_token(credentials.credentials, settings)
            user = session.get(User, user_id)
            if user is None or user.auth_disabled:
                raise ValueError("Invalid user")
    except ValueError:
        _security_failure(request, "invalid_credentials")
        raise unauthorized from None
    principal = Principal(user_id=user.id, tenant_id=user.tenant_id, role=user.role)
    enforce_rate_limit(settings, principal.tenant_id, principal.user_id)
    ip, request_id = _request_info(request)
    record_audit(session, tenant_id=user.tenant_id, actor_user_id=user.id,
                 event_type="auth.success", action="authenticate", outcome="success",
                 details={"auth": settings.auth_mode, "request_id": request_id}, ip=ip)
    request.state.auth_session = session
    request.state.auth_mode = settings.auth_mode
    return principal


def get_tenant_context(principal: Annotated[Principal, Depends(get_principal)]) -> int:
    return principal.tenant_id


def require_role(min_role: Role):
    def check(principal: Annotated[Principal, Depends(get_principal)],
              request: Request = None) -> Principal:
        if _role_rank[principal.role] < _role_rank[min_role]:
            _audit_denial(request, principal, min_role.value)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return principal

    return check


def _audit_denial(request: Request | None, principal: Principal, action: str) -> None:
    if request is not None and hasattr(request.state, "auth_session"):
        ip, request_id = _request_info(request)
        record_audit(request.state.auth_session, tenant_id=principal.tenant_id,
                     actor_user_id=principal.user_id, event_type="authorization.denied",
                     action=action, outcome="denied",
                     details={"auth": request.state.auth_mode, "request_id": request_id}, ip=ip)


def require_permission(permission: str):
    allowed = PERMISSIONS[permission]

    def check(principal: Annotated[Principal, Depends(get_principal)],
              request: Request = None) -> Principal:
        if principal.role not in allowed:
            _audit_denial(request, principal, permission)
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return principal

    return check


def scoped_select(model, principal: Principal):
    if not hasattr(model, "tenant_id"):
        raise ValueError("Model is not tenant-owned")
    return select(model).where(model.tenant_id == principal.tenant_id)
