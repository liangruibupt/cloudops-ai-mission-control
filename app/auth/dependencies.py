from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dev import verify_dev_token
from app.core.config import Settings, get_settings
from app.persistence.models import Role, User
from app.persistence.session import get_session


class Principal(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: int
    tenant_id: int
    role: Role


_bearer = HTTPBearer(auto_error=False)
_role_rank = {Role.viewer: 0, Role.operator: 1, Role.admin: 2}


def get_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> Principal:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        user_id = verify_dev_token(credentials.credentials, settings)
    except ValueError:
        raise unauthorized from None
    user = session.get(User, user_id)
    if user is None:
        raise unauthorized
    return Principal(user_id=user.id, tenant_id=user.tenant_id, role=user.role)


def get_tenant_context(principal: Annotated[Principal, Depends(get_principal)]) -> int:
    return principal.tenant_id


def require_role(min_role: Role):
    def check(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if _role_rank[principal.role] < _role_rank[min_role]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        return principal

    return check


def scoped_select(model, principal: Principal):
    if not hasattr(model, "tenant_id"):
        raise ValueError("Model is not tenant-owned")
    return select(model).where(model.tenant_id == principal.tenant_id)
