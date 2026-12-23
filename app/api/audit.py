from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal, require_permission, scoped_select
from app.core.redaction import redact
from app.persistence.models import AuditLog
from app.persistence.session import get_session

router = APIRouter(tags=["audit"])


@router.get("/api/audit-logs")
def audit_logs(
    principal: Annotated[Principal, Depends(require_permission("audit_read"))],
    session: Annotated[Session, Depends(get_session)],
    event_type: str | None = None,
    actor: Annotated[int | None, Query(gt=0)] = None,
    start: datetime | None = None,
    end: datetime | None = None,
    page: Annotated[int, Query(ge=1, le=2147483647)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    if start and end:
        try:
            if start > end:
                raise HTTPException(status_code=422, detail="Invalid time range")
        except TypeError:
            raise HTTPException(status_code=422, detail="Invalid time range") from None
    statement = scoped_select(AuditLog, principal)
    if event_type is not None:
        statement = statement.where(AuditLog.event_type == event_type)
    if actor is not None:
        statement = statement.where(AuditLog.actor_user_id == actor)
    if start is not None:
        statement = statement.where(AuditLog.created_at >= start)
    if end is not None:
        statement = statement.where(AuditLog.created_at <= end)
    total = session.scalar(select(func.count()).select_from(statement.subquery()))
    items = session.scalars(statement.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
                            .offset((page - 1) * page_size).limit(page_size)).all()
    return {
        "items": [
            {"id": row.id, "tenant_id": row.tenant_id, "actor_user_id": row.actor_user_id,
             "event_type": row.event_type, "action": row.action, "resource_type": row.resource_type,
             "resource_id": row.resource_id, "outcome": row.outcome, "details": redact(row.details),
             "ip": row.ip, "created_at": row.created_at}
            for row in items
        ],
        "total": total, "page": page, "page_size": page_size,
    }
