import time
from datetime import UTC, datetime
from hashlib import sha256

from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.api.schemas.incidents import IncidentCreate
from app.cloud.adapters import get_cloud_adapter
from app.core.audit import record_audit
from app.persistence.models import (
    ApprovalOperation,
    ApprovalRequest,
    ApprovalStatus,
    AutomationExecution,
    Incident,
    IncidentResource,
    Resource,
)
from app.persistence.retry import transient_database_error

MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 1.0
OPERATION_TIMEOUT_SECONDS = 30.0


class TransientAutomationError(Exception):
    pass


class AutomationTimeout(Exception):
    pass


def now() -> datetime:
    return datetime.now(UTC)


def execution_key(approval: ApprovalRequest) -> str:
    raw = f"{approval.tenant_id}:{approval.id}:{approval.operation.value}"
    return sha256(raw.encode()).hexdigest()


def _result(resource: Resource | None) -> dict:
    if resource is None:
        raise ValueError("Target resource not found")
    return {"resource_id": resource.id, "state": resource.state, "tags": resource.tags}


def _perform(session: Session, approval: ApprovalRequest) -> dict:
    operation = approval.operation
    if operation in {
        ApprovalOperation.start_vm,
        ApprovalOperation.stop_vm,
        ApprovalOperation.restart_vm,
        ApprovalOperation.add_tag,
    }:
        resource = session.scalar(select(Resource).where(
            Resource.id == approval.target_resource_id,
            Resource.tenant_id == approval.tenant_id,
        ))
        if resource is None:
            raise ValueError("Target resource not found")
        adapter = get_cloud_adapter(resource.provider, session, approval.tenant_id)
        if operation == ApprovalOperation.start_vm:
            return _result(adapter.start_vm(resource.id))
        if operation == ApprovalOperation.stop_vm:
            return _result(adapter.stop_vm(resource.id))
        if operation == ApprovalOperation.restart_vm:
            return _result(adapter.restart_vm(resource.id))
        return _result(adapter.add_tag(
            resource.id, approval.params["key"], approval.params["value"]
        ))
    if operation == ApprovalOperation.create_incident:
        body = IncidentCreate.model_validate(approval.params)
        incident = Incident(
            tenant_id=approval.tenant_id, severity=body.severity, status=body.status,
            detected_at=body.detected_at, summary=body.summary, is_synthetic=body.synthetic,
        )
        session.add(incident)
        session.flush()
        session.add_all(
            IncidentResource(
                tenant_id=approval.tenant_id, incident_id=incident.id, resource_id=resource_id
            )
            for resource_id in sorted(set(body.resource_ids))
        )
        session.flush()
        return {"incident_id": incident.id, "status": incident.status}
    incident_id = int(approval.params["incident_id"])
    incident = session.scalar(select(Incident).where(
        Incident.id == incident_id, Incident.tenant_id == approval.tenant_id
    ))
    if incident is None:
        raise ValueError("Incident not found")
    return {
        "incident_id": incident.id, "severity": incident.severity,
        "status": incident.status, "summary": incident.summary,
        "detected_at": incident.detected_at.isoformat(),
    }


def _compensate(session: Session, approval: ApprovalRequest, before: Resource | None) -> dict | None:
    if before is None or approval.target_resource_id is None:
        return None
    adapter = get_cloud_adapter(before.provider, session, approval.tenant_id)
    if approval.operation == ApprovalOperation.add_tag:
        key = approval.params["key"]
        if key in before.tags:
            resource = adapter.add_tag(approval.target_resource_id, key, before.tags[key])
        else:
            resource = adapter.remove_tag(approval.target_resource_id, key)
    elif approval.operation == ApprovalOperation.stop_vm and before.state == "running":
        resource = adapter.start_vm(approval.target_resource_id)
    elif approval.operation == ApprovalOperation.start_vm and before.state in {
        "stopped", "deallocated",
    }:
        resource = adapter.stop_vm(approval.target_resource_id)
    else:
        return None
    return _result(resource)


def _audit(
    session: Session, approval: ApprovalRequest, action: str, outcome: str, details: dict
) -> None:
    record_audit(
        session, tenant_id=approval.tenant_id, actor_user_id=approval.decided_by_user_id,
        event_type="automation.execution", action=action, outcome=outcome,
        resource_type="approval_request", resource_id=str(approval.id), details=details,
    )


def execute_approval(
    session: Session,
    approval_id: int,
    *,
    clock=now,
    sleep=time.sleep,
    max_attempts: int = MAX_ATTEMPTS,
    timeout_seconds: float = OPERATION_TIMEOUT_SECONDS,
    backoff_seconds: float = BACKOFF_SECONDS,
) -> dict | None:
    approval = session.get(ApprovalRequest, approval_id)
    if approval is None:
        return None
    if approval.status != ApprovalStatus.approved:
        latest = session.scalar(
            select(AutomationExecution)
            .where(AutomationExecution.approval_request_id == approval_id)
            .order_by(AutomationExecution.attempt.desc())
        )
        return {"status": approval.status.value, "result": latest.result if latest else None}

    claimed = session.execute(
        update(ApprovalRequest)
        .where(
            ApprovalRequest.id == approval_id,
            ApprovalRequest.tenant_id == approval.tenant_id,
            ApprovalRequest.status == ApprovalStatus.approved,
        )
        .values(status=ApprovalStatus.executing)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        session.rollback()
        return None
    session.commit()
    session.refresh(approval)

    before = None
    if approval.target_resource_id is not None:
        before = session.scalar(select(Resource).where(
            Resource.id == approval.target_resource_id,
            Resource.tenant_id == approval.tenant_id,
        ))
        if before is not None:
            session.expunge(before)

    key = execution_key(approval)
    last_error = "Automation failed."
    for attempt in range(1, max_attempts + 1):
        started = clock()
        execution = AutomationExecution(
            tenant_id=approval.tenant_id, approval_request_id=approval.id, attempt=attempt,
            status="executing", started_at=started, idempotency_key=f"{key}:{attempt}",
        )
        session.add(execution)
        session.commit()
        _audit(session, approval, "attempt_started", "in_progress", {
            "attempt": attempt, "idempotency_key": key,
        })
        try:
            result = _perform(session, approval)
            if (clock() - started).total_seconds() > timeout_seconds:
                raise AutomationTimeout
        except Exception as exc:  # noqa: BLE001 - persist bounded failure details
            transient = isinstance(exc, TransientAutomationError) or (
                isinstance(exc, DBAPIError) and transient_database_error(exc)
            )
            if isinstance(exc, AutomationTimeout):
                last_error = "Operation timed out."
            elif transient:
                last_error = "Transient operation failure."
            else:
                last_error = "Automation failed."
            session.rollback()
            execution = session.get(AutomationExecution, execution.id)
            execution.status = "retrying" if transient and attempt < max_attempts else "failed"
            execution.finished_at = clock()
            execution.error = last_error
            session.commit()
            _audit(session, approval, execution.status, "failure", {
                "attempt": attempt, "idempotency_key": key, "error": last_error,
            })
            if transient and attempt < max_attempts:
                sleep(backoff_seconds * (2 ** (attempt - 1)))
                continue
            break
        execution.status = "succeeded"
        execution.finished_at = clock()
        execution.result = result
        approval.status = ApprovalStatus.succeeded
        session.commit()
        _audit(session, approval, "succeeded", "success", {
            "attempt": attempt, "idempotency_key": key,
        })
        return {"status": "succeeded", "result": result}

    session.rollback()
    approval = session.get(ApprovalRequest, approval_id)
    execution = session.scalar(
        select(AutomationExecution)
        .where(AutomationExecution.approval_request_id == approval_id)
        .order_by(AutomationExecution.attempt.desc())
    )
    try:
        compensation = _compensate(session, approval, before)
    except Exception:  # noqa: BLE001 - compensation failure is recorded separately
        compensation = None
    if compensation is not None:
        execution.compensation_status = "succeeded"
        execution.compensation_result = compensation
        approval.status = ApprovalStatus.compensated
        status = "compensated"
    else:
        approval.status = ApprovalStatus.failed
        status = "failed"
    execution.status = status
    execution.finished_at = clock()
    execution.error = last_error
    session.commit()
    _audit(session, approval, status, "failure", {
        "idempotency_key": key, "error": last_error,
        "compensation_status": execution.compensation_status,
    })
    return {"status": status, "result": execution.result}


def recover_stale_execution(session: Session, approval_id: int, *, cutoff: datetime) -> bool:
    approval = session.scalar(select(ApprovalRequest).where(
        ApprovalRequest.id == approval_id,
        ApprovalRequest.status == ApprovalStatus.executing,
    ))
    if approval is None:
        return False
    latest = session.scalar(
        select(AutomationExecution)
        .where(AutomationExecution.approval_request_id == approval_id)
        .order_by(AutomationExecution.attempt.desc())
    )
    if latest is not None:
        started_at = (
            latest.started_at.replace(tzinfo=UTC)
            if latest.started_at.utcoffset() is None
            else latest.started_at.astimezone(UTC)
        )
        cutoff = cutoff.replace(tzinfo=UTC) if cutoff.utcoffset() is None else cutoff.astimezone(UTC)
        if started_at > cutoff:
            return False
    if latest is not None:
        latest.status = "failed"
        latest.finished_at = now()
        latest.error = "Worker stopped during execution; operation was not replayed."
    approval.status = ApprovalStatus.failed
    session.commit()
    _audit(session, approval, "worker_lost", "failure", {
        "idempotency_key": execution_key(approval),
        "error": "Worker stopped during execution; operation was not replayed.",
    })
    return True


def approved_ids(session: Session) -> list[int]:
    return list(session.scalars(select(ApprovalRequest.id).where(
        ApprovalRequest.status == ApprovalStatus.approved
    )))
