import time
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_ready
from sqlalchemy import case, func, select, update
from sqlalchemy.exc import DBAPIError

from app.ai.orchestrator import Step, run_investigation
from app.ai.providers import get_ai_provider
from app.ai.tools import ToolContext
from app.auth.dependencies import Principal
from app.core.config import get_settings
from app.persistence import session as session_module
from app.persistence.models import Investigation, InvestigationStep, User
from app.persistence.retry import transient_database_error
from app.workflows.celery_app import celery_app

STALE_AFTER = timedelta(minutes=10)


def now():
    return datetime.now(UTC)


def _database(operation):
    for attempt in range(3):
        try:
            with session_module.SessionLocal() as session:
                value = operation(session)
                session.commit()
                return value
        except DBAPIError as exc:
            if not transient_database_error(exc) or attempt == 2:
                raise
            time.sleep(2**attempt)


@celery_app.task
def reconcile_stale_investigations():
    cutoff = now() - STALE_AFTER

    def reconcile(session):
        session.execute(
            update(Investigation)
            .where(
                Investigation.status == "running",
                func.coalesce(Investigation.heartbeat_at, Investigation.started_at,
                              Investigation.created_at) < cutoff,
            )
            .values(status="interrupted", finished_at=now(),
                    error="Worker heartbeat expired; investigation interrupted.")
        )

    _database(reconcile)


@worker_ready.connect
def _reconcile_on_startup(**kwargs):
    reconcile_stale_investigations()


class InvestigationInterrupted(Exception):
    pass


@celery_app.task(acks_late=True, reject_on_worker_lost=True, soft_time_limit=300, time_limit=330)
def run_investigation_task(investigation_id: int):
    def claim(session):
        claimed = session.execute(
            update(Investigation)
            .where(Investigation.id == investigation_id, Investigation.status == "queued")
            .values(status="running", started_at=now(), heartbeat_at=now())
        )
        if not claimed.rowcount:
            return None
        investigation = session.get(Investigation, investigation_id)
        tenant_id = investigation.tenant_id
        question = investigation.question
        provider_name = investigation.provider
        user = session.get(User, investigation.created_by)
        if user is None or user.tenant_id != tenant_id or user.auth_disabled:
            return tenant_id, question, provider_name, None
        return tenant_id, question, provider_name, Principal(
            user_id=user.id, tenant_id=tenant_id, role=user.role
        )

    claimed = _database(claim)
    if claimed is None:
        return
    tenant_id, question, provider_name, principal = claimed
    if principal is None:
        _finish(investigation_id, "failed", error="Investigation creator is unavailable.")
        return

    sequence = 0

    def cancelled():
        def check(session):
            state = session.execute(
                select(Investigation.cancel_requested, Investigation.status)
                .where(Investigation.id == investigation_id)
            ).one_or_none()
            return state is None or state.cancel_requested or state.status != "running"

        return _database(check)

    def save_step(step: Step):
        nonlocal sequence
        sequence += 1

        def save(session):
            advanced = session.execute(
                update(Investigation)
                .where(Investigation.id == investigation_id, Investigation.status == "running",
                       Investigation.progress == sequence - 1)
                .values(progress=sequence, heartbeat_at=now())
            )
            if not advanced.rowcount:
                existing = session.scalar(
                    select(InvestigationStep).where(
                        InvestigationStep.investigation_id == investigation_id,
                        InvestigationStep.sequence == sequence,
                    )
                )
                if existing and existing.tool_name == step.tool_name and (
                    existing.arguments == step.arguments
                    and existing.result_summary == step.result_summary
                    and existing.cited_evidence_ids == step.cited_ids
                ):
                    return
                raise InvestigationInterrupted()
            session.add(InvestigationStep(
                tenant_id=tenant_id, investigation_id=investigation_id, sequence=sequence,
                kind="tool", tool_name=step.tool_name, arguments=step.arguments,
                result_summary=step.result_summary, cited_evidence_ids=step.cited_ids,
            ))

        _database(save)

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
    except InvestigationInterrupted:
        return
    except Exception:  # noqa: BLE001 - persist failure without exposing provider details
        _finish(investigation_id, "failed", error="Investigation failed.")


def _finish(investigation_id: int, status: str, *, result=None, error=None):
    def finish(session):
        session.execute(
            update(Investigation)
            .where(Investigation.id == investigation_id, Investigation.status == "running")
            .values(
                status=case((Investigation.cancel_requested.is_(True), "cancelled"), else_=status),
                result=result, error=error, finished_at=now(), heartbeat_at=now(),
            )
        )

    _database(finish)
