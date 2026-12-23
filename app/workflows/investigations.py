from dataclasses import asdict
from datetime import UTC, datetime

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import case, select, update

from app.ai.orchestrator import Step, run_investigation
from app.ai.providers import get_ai_provider
from app.ai.tools import ToolContext
from app.auth.dependencies import Principal
from app.core.config import get_settings
from app.persistence import session as session_module
from app.persistence.models import Investigation, InvestigationStep, User
from app.workflows.celery_app import celery_app


def now():
    return datetime.now(UTC)


@celery_app.task(acks_late=True, soft_time_limit=300, time_limit=330)
def run_investigation_task(investigation_id: int):
    with session_module.SessionLocal() as session:
        claimed = session.execute(
            update(Investigation)
            .where(Investigation.id == investigation_id, Investigation.status == "queued")
            .values(status="running", started_at=now(), heartbeat_at=now())
        )
        session.commit()
        if not claimed.rowcount:
            return
        investigation = session.get(Investigation, investigation_id)
        tenant_id = investigation.tenant_id
        question = investigation.question
        provider_name = investigation.provider
        user = session.get(User, investigation.created_by)
        if user is None or user.tenant_id != tenant_id:
            _finish(investigation_id, "failed", error="Investigation creator is unavailable.")
            return
        principal = Principal(user_id=user.id, tenant_id=tenant_id, role=user.role)

    sequence = 0

    def cancelled():
        with session_module.SessionLocal() as session:
            state = session.execute(
                select(Investigation.cancel_requested, Investigation.status)
                .where(Investigation.id == investigation_id)
            ).one_or_none()
            return state is None or state.cancel_requested or state.status != "running"

    def save_step(step: Step):
        nonlocal sequence
        sequence += 1
        with session_module.SessionLocal() as session:
            session.add(InvestigationStep(
                tenant_id=tenant_id, investigation_id=investigation_id, sequence=sequence,
                kind="tool", tool_name=step.tool_name, arguments=step.arguments,
                result_summary=step.result_summary, cited_evidence_ids=step.cited_ids,
            ))
            session.execute(
                update(Investigation).where(Investigation.id == investigation_id)
                .values(progress=sequence, heartbeat_at=now())
            )
            session.commit()

    try:
        settings = get_settings().model_copy(update={"ai_provider": provider_name})
        provider = get_ai_provider(settings)
        with session_module.SessionLocal() as session:
            result = run_investigation(
                question, ToolContext(principal, session), provider,
                on_step=save_step, is_cancelled=cancelled,
            )
        status = {
            "completed": "completed", "cancelled": "cancelled",
            "time_limit": "timed_out", "provider_timeout": "timed_out",
        }.get(result.status, "failed")
        _finish(investigation_id, status, result=asdict(result),
                error=None if status in {"completed", "cancelled"} else result.status)
    except SoftTimeLimitExceeded:
        _finish(investigation_id, "timed_out", error="Investigation timed out.")
    except Exception:  # noqa: BLE001 - persist failure without exposing provider details
        _finish(investigation_id, "failed", error="Investigation failed.")


def _finish(investigation_id: int, status: str, *, result=None, error=None):
    with session_module.SessionLocal() as session:
        session.execute(
            update(Investigation)
            .where(Investigation.id == investigation_id, Investigation.status == "running")
            .values(
                status=case((Investigation.cancel_requested.is_(True), "cancelled"), else_=status),
                result=result, error=error, finished_at=now(), heartbeat_at=now(),
            )
        )
        session.commit()
