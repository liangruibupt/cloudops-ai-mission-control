from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas.incidents import IncidentCreate
from app.auth.dependencies import Principal, scoped_select
from app.core.audit import record_audit
from app.core.config import get_settings
from app.persistence.models import (
    ApprovalOperation,
    ApprovalRequest,
    ApprovalSource,
    ApprovalStatus,
    Incident,
    Investigation,
    Provider,
    Resource,
)


class ApprovalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: ApprovalOperation
    target_resource_id: int | None = Field(default=None, gt=0)
    params: dict = Field(default_factory=dict)
    investigation_id: int | None = Field(default=None, gt=0)
    expires_at: datetime | None = None
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=255)


class TagParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1)
    value: str


class ReportParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    incident_id: int = Field(gt=0, strict=True)


TRANSITIONS = {
    ApprovalStatus.pending: {ApprovalStatus.approved, ApprovalStatus.rejected, ApprovalStatus.expired},
    ApprovalStatus.approved: {ApprovalStatus.executing},
    ApprovalStatus.executing: {
        ApprovalStatus.succeeded, ApprovalStatus.failed, ApprovalStatus.compensated,
    },
}


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.utcoffset() is None else value.astimezone(UTC)


def _tenant_item(session: Session, principal: Principal, model, item_id: int):
    item = session.scalar(scoped_select(model, principal).where(model.id == item_id))
    if item is None:
        raise HTTPException(status_code=404, detail=f"{model.__name__} not found")
    return item


def build_preview(session: Session, principal: Principal, body: ApprovalCreate) -> dict:
    operation = body.operation
    resource_ops = {
        ApprovalOperation.start_vm, ApprovalOperation.stop_vm,
        ApprovalOperation.restart_vm, ApprovalOperation.add_tag,
    }
    if operation in resource_ops:
        if body.target_resource_id is None:
            raise ValueError("A target resource is required")
        resource = _tenant_item(session, principal, Resource, body.target_resource_id)
        target = {
            "id": resource.id, "type": resource.resource_type,
            "provider": resource.provider.value, "name": resource.tags.get("name"),
        }
        if operation == ApprovalOperation.add_tag:
            tag = TagParams.model_validate(body.params)
            before = dict(resource.tags)
            after = {**before, tag.key: tag.value}
            change = {"field": "tags", "before": before, "after": after}
        else:
            if resource.resource_type not in {"vm", "ec2"}:
                raise ValueError("VM operations require a virtual machine")
            if body.params:
                raise ValueError("VM operations do not accept parameters")
            stop_state = (
                "deallocated"
                if resource.provider == Provider.azure and get_settings().cloud_provider == "azure"
                else "stopped"
            )
            after = {
                ApprovalOperation.start_vm: "running",
                ApprovalOperation.stop_vm: stop_state,
                ApprovalOperation.restart_vm: "running",
            }[operation]
            change = {"field": "power state", "before": resource.state, "after": after}
            if operation == ApprovalOperation.restart_vm:
                change["effect"] = "restart"
        return {"target": target, "operation": operation.value, "change": change}

    if body.target_resource_id is not None:
        raise ValueError("This operation does not accept a target resource")
    if operation == ApprovalOperation.create_incident:
        incident = IncidentCreate.model_validate(body.params)
        for resource_id in set(incident.resource_ids):
            _tenant_item(session, principal, Resource, resource_id)
        return {
            "target": "new incident", "operation": operation.value,
            "change": {"before": None, "after": incident.model_dump(mode="json")},
        }
    report = ReportParams.model_validate(body.params)
    incident = _tenant_item(session, principal, Incident, report.incident_id)
    return {
        "target": {"incident_id": incident.id}, "operation": operation.value,
        "change": {"before": None, "after": "incident report"},
    }


def create_request(
    session: Session, principal: Principal, body: ApprovalCreate, source: ApprovalSource
) -> ApprovalRequest:
    now = datetime.now(UTC)
    expires_at = _utc(body.expires_at) if body.expires_at else now + timedelta(hours=24)
    if expires_at <= now:
        raise ValueError("Expiry must be in the future")
    if body.investigation_id is not None:
        _tenant_item(session, principal, Investigation, body.investigation_id)
    preview = build_preview(session, principal, body)
    item = ApprovalRequest(
        tenant_id=principal.tenant_id, requester_user_id=principal.user_id,
        source=source, investigation_id=body.investigation_id, operation=body.operation,
        target_resource_id=body.target_resource_id, params=body.params, change_preview=preview,
        status=ApprovalStatus.pending, expires_at=expires_at,
        idempotency_key=body.idempotency_key or str(uuid4()),
    )
    session.add(item)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Approval request conflicts") from None
    session.refresh(item)
    return item


def expire_pending(session: Session, tenant_id: int | None = None) -> int:
    statement = update(ApprovalRequest).where(
        ApprovalRequest.status == ApprovalStatus.pending,
        ApprovalRequest.expires_at <= datetime.now(UTC),
    )
    if tenant_id is not None:
        statement = statement.where(ApprovalRequest.tenant_id == tenant_id)
    result = session.execute(
        statement.values(status=ApprovalStatus.expired).execution_options(synchronize_session=False)
    )
    session.commit()
    session.expire_all()
    return result.rowcount


def get_request(session: Session, principal: Principal, request_id: int) -> ApprovalRequest:
    expire_pending(session, principal.tenant_id)
    return _tenant_item(session, principal, ApprovalRequest, request_id)


def transition(
    session: Session, item: ApprovalRequest, destination: ApprovalStatus,
    *, principal: Principal | None = None, comment: str | None = None,
) -> ApprovalRequest:
    if destination not in TRANSITIONS.get(item.status, set()):
        raise ValueError("Invalid approval transition")
    deciding = destination in {ApprovalStatus.approved, ApprovalStatus.rejected}
    if deciding:
        if principal is None or principal.tenant_id != item.tenant_id:
            raise ValueError("A tenant decision maker is required")
        if principal.user_id == item.requester_user_id:
            raise HTTPException(status_code=403, detail="Cannot decide your own request")
        if not comment or not comment.strip():
            raise ValueError("A decision comment is required")
    now = datetime.now(UTC)
    statement = update(ApprovalRequest).where(
        ApprovalRequest.id == item.id, ApprovalRequest.tenant_id == item.tenant_id,
        ApprovalRequest.status == item.status,
    )
    if item.status == ApprovalStatus.pending:
        if destination == ApprovalStatus.expired:
            statement = statement.where(ApprovalRequest.expires_at <= now)
        else:
            statement = statement.where(ApprovalRequest.expires_at > now)
    values = {"status": destination}
    if deciding:
        values.update(decided_by_user_id=principal.user_id, decided_at=now,
                      decision_comment=comment.strip())
    result = session.execute(statement.values(**values).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        session.rollback()
        expire_pending(session, item.tenant_id)
        raise ValueError("Approval has expired or changed")
    if deciding:
        record_audit(
            session, tenant_id=item.tenant_id, actor_user_id=principal.user_id,
            event_type="approval.decision", action=destination.value, outcome="success",
            resource_type="approval_request", resource_id=str(item.id),
            details={"comment": comment.strip()},
        )
    else:
        session.commit()
    session.refresh(item)
    return item
