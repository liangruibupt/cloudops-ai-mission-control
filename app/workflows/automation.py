from datetime import timedelta

from sqlalchemy import select

from app.core.audit import record_audit
from app.domain import automation
from app.persistence import session as session_module
from app.persistence.models import ApprovalRequest, ApprovalStatus
from app.workflows.celery_app import celery_app

STALE_AFTER = timedelta(minutes=2)


@celery_app.task(
    name="app.workflows.automation.run_automation",
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=60,
    time_limit=70,
)
def run_automation(approval_id: int):
    with session_module.SessionLocal() as session:
        return automation.execute_approval(session, approval_id)


def enqueue_automation(approval_id: int) -> None:
    run_automation.delay(approval_id)


@celery_app.task(name="app.workflows.automation.recover_automation")
def recover_automation():
    with session_module.SessionLocal() as session:
        cutoff = automation.now() - STALE_AFTER
        executing_ids = session.scalars(select(ApprovalRequest.id).where(
            ApprovalRequest.status == ApprovalStatus.executing
        )).all()
        recovered = sum(
            automation.recover_stale_execution(session, approval_id, cutoff=cutoff)
            for approval_id in executing_ids
        )
        approved = automation.approved_ids(session)

    enqueued = 0
    for approval_id in approved:
        try:
            enqueue_automation(approval_id)
            enqueued += 1
        except Exception:  # noqa: BLE001 - keep approval approved for the next recovery pass
            with session_module.SessionLocal() as session:
                approval = session.get(ApprovalRequest, approval_id)
                if approval is not None and approval.status == ApprovalStatus.approved:
                    record_audit(
                        session, tenant_id=approval.tenant_id,
                        actor_user_id=approval.decided_by_user_id,
                        event_type="automation.enqueue", action="enqueue",
                        outcome="failure", resource_type="approval_request",
                        resource_id=str(approval.id),
                        details={"error": "Automation enqueue failed; will retry."},
                    )
    return {"recovered": recovered, "enqueued": enqueued}


@celery_app.task(name="app.workflows.automation.recover_lost_execution")
def recover_lost_execution(approval_id: int):
    with session_module.SessionLocal() as session:
        return automation.recover_stale_execution(
            session, approval_id, cutoff=automation.now() - STALE_AFTER
        )
