from sqlalchemy.orm import Session

from app.core.redaction import redact
from app.persistence.models import AuditLog


def record_audit(
    session: Session, *, tenant_id: int, actor_user_id: int | None, event_type: str,
    action: str, outcome: str, resource_type: str = "request", resource_id: str = "",
    details: dict | None = None, ip: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        tenant_id=tenant_id, actor_user_id=actor_user_id, event_type=event_type,
        action=action, outcome=outcome, resource_type=resource_type, resource_id=resource_id,
        details=redact(details or {}), ip=ip,
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry
