from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.tools import TOOLS, ToolContext
from app.auth.dependencies import Principal
from app.auth.dev import mint_dev_token
from app.core.config import Settings, get_settings
from app.domain import automation
from app.main import create_app
from app.persistence.base import Base
from app.persistence.models import (
    ApprovalOperation,
    ApprovalRequest,
    ApprovalSource,
    ApprovalStatus,
    AuditLog,
    AutomationExecution,
    CloudAccount,
    Provider,
    Resource,
    Role,
    Tenant,
    User,
)
from app.persistence.session import get_session
from app.workflows.automation import run_automation
from app.workflows.celery_app import celery_app


@pytest.fixture
def database(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        session.add_all([
            Tenant(id=1, name="first"), Tenant(id=2, name="second"),
            User(id=1, tenant_id=1, role=Role.operator),
            User(id=2, tenant_id=1, role=Role.admin),
            User(id=3, tenant_id=1, role=Role.viewer),
            User(id=4, tenant_id=2, role=Role.admin),
            CloudAccount(id=1, tenant_id=1, provider=Provider.azure),
            CloudAccount(id=2, tenant_id=2, provider=Provider.aws),
            Resource(
                id=1, tenant_id=1, cloud_account_id=1, provider=Provider.azure,
                resource_type="vm", region="test", state="running", tags={"name": "vm"},
            ),
            Resource(
                id=2, tenant_id=2, cloud_account_id=2, provider=Provider.aws,
                resource_type="vm", region="test", state="running", tags={},
            ),
        ])
        session.commit()
    monkeypatch.setattr("app.persistence.session.SessionLocal", factory)
    yield engine, factory
    engine.dispose()


def create_approval(factory, *, status=ApprovalStatus.approved, operation=ApprovalOperation.stop_vm,
                    params=None, target_resource_id=1):
    with factory() as session:
        item = ApprovalRequest(
            tenant_id=1, requester_user_id=1, source=ApprovalSource.user,
            operation=operation, target_resource_id=target_resource_id,
            params=params or {}, change_preview={}, status=status,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            idempotency_key=f"request-{datetime.now(UTC).timestamp()}",
        )
        session.add(item)
        session.commit()
        return item.id


class FakeClock:
    def __init__(self):
        self.value = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self):
        return self.value

    def sleep(self, seconds):
        self.value += timedelta(seconds=seconds)


def test_approved_execution_and_duplicate_delivery_are_idempotent(database):
    _, factory = database
    approval_id = create_approval(factory)
    with factory() as session:
        first = automation.execute_approval(session, approval_id)
        second = automation.execute_approval(session, approval_id)
        assert first["status"] == second["status"] == "succeeded"
        assert session.get(Resource, 1).state == "stopped"
        assert session.scalar(select(func.count()).select_from(AutomationExecution)) == 1
        assert session.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.event_type == "automation.execution"
        )) == 2


def test_success_audit_failure_cannot_repeat_committed_operation(database, monkeypatch):
    _, factory = database
    approval_id = create_approval(factory)
    original_perform = automation._perform
    calls = 0

    def perform(session, approval):
        nonlocal calls
        calls += 1
        return original_perform(session, approval)

    original_audit = automation._audit

    def fail_success_audit(session, approval, action, outcome, details):
        if action == "succeeded":
            raise RuntimeError("audit unavailable")
        original_audit(session, approval, action, outcome, details)

    monkeypatch.setattr(automation, "_perform", perform)
    monkeypatch.setattr(automation, "_audit", fail_success_audit)
    with factory() as session:
        with pytest.raises(RuntimeError, match="audit unavailable"):
            automation.execute_approval(session, approval_id)
        result = automation.execute_approval(session, approval_id)
        assert result["status"] == "succeeded"
        assert calls == 1
        assert session.scalar(select(AutomationExecution).where(
            AutomationExecution.approval_request_id == approval_id
        )).status == "succeeded"


@pytest.mark.parametrize(
    "status", [ApprovalStatus.pending, ApprovalStatus.rejected, ApprovalStatus.expired]
)
def test_non_approved_requests_never_execute(database, status):
    _, factory = database
    approval_id = create_approval(factory, status=status)
    with factory() as session:
        result = automation.execute_approval(session, approval_id)
        assert result["status"] == status.value
        assert session.get(Resource, 1).state == "running"
        assert session.scalar(select(func.count()).select_from(AutomationExecution)) == 0


def test_transient_failure_retries_with_exponential_backoff(database, monkeypatch):
    _, factory = database
    approval_id = create_approval(factory)
    original = automation._perform
    calls = 0
    clock = FakeClock()
    sleeps = []

    def perform(session, approval):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise automation.TransientAutomationError
        return original(session, approval)

    monkeypatch.setattr(automation, "_perform", perform)
    with factory() as session:
        result = automation.execute_approval(
            session, approval_id, clock=clock, sleep=lambda seconds: (sleeps.append(seconds),
                                                                       clock.sleep(seconds))
        )
        assert result["status"] == "succeeded"
        attempts = session.scalars(
            select(AutomationExecution).order_by(AutomationExecution.attempt)
        ).all()
        assert [item.status for item in attempts] == ["retrying", "succeeded"]
        assert sleeps == [1.0]


def test_retry_exhaustion_and_timeout_fail(database, monkeypatch):
    _, factory = database
    approval_id = create_approval(factory, operation=ApprovalOperation.create_incident,
                                  target_resource_id=None)
    monkeypatch.setattr(
        automation, "_perform",
        lambda session, approval: (_ for _ in ()).throw(automation.TransientAutomationError()),
    )
    with factory() as session:
        result = automation.execute_approval(session, approval_id, sleep=lambda _: None)
        assert result["status"] == "failed"
        assert session.scalar(select(func.count()).select_from(AutomationExecution)) == 3

    second_id = create_approval(factory, operation=ApprovalOperation.create_incident,
                                target_resource_id=None)
    clock = FakeClock()

    def slow_operation(session, approval):
        clock.value += timedelta(seconds=31)
        return {"ok": True}

    monkeypatch.setattr(automation, "_perform", slow_operation)
    with factory() as session:
        result = automation.execute_approval(
            session, second_id, clock=clock, timeout_seconds=30
        )
        assert result["status"] == "failed"
        latest = session.scalar(select(AutomationExecution).where(
            AutomationExecution.approval_request_id == second_id
        ))
        assert latest.error == "Operation timed out."


def test_failed_tag_operation_is_compensated(database, monkeypatch):
    _, factory = database
    approval_id = create_approval(
        factory, operation=ApprovalOperation.add_tag, params={"key": "team", "value": "ops"}
    )
    original = automation._perform

    def mutate_then_fail(session, approval):
        original(session, approval)
        raise ValueError("simulated failure")

    monkeypatch.setattr(automation, "_perform", mutate_then_fail)
    with factory() as session:
        result = automation.execute_approval(session, approval_id)
        execution = session.scalar(select(AutomationExecution))
        assert result["status"] == "compensated"
        assert execution.compensation_status == "succeeded"
        assert "team" not in session.get(Resource, 1).tags


def test_create_incident_and_generate_report(database):
    _, factory = database
    incident_id = create_approval(
        factory,
        operation=ApprovalOperation.create_incident,
        target_resource_id=None,
        params={
            "severity": "high", "status": "open",
            "detected_at": "2026-01-01T00:00:00Z",
            "summary": "Approved incident", "resource_ids": [1],
        },
    )
    with factory() as session:
        created = automation.execute_approval(session, incident_id)
        assert created["status"] == "succeeded"
        report_id = create_approval(
            factory,
            operation=ApprovalOperation.generate_report,
            target_resource_id=None,
            params={"incident_id": created["result"]["incident_id"]},
        )
        report = automation.execute_approval(session, report_id)
        assert report["status"] == "succeeded"
        assert report["result"]["summary"] == "Approved incident"


def test_stale_worker_is_failed_without_replaying(database, monkeypatch):
    _, factory = database
    approval_id = create_approval(factory)
    with factory() as session:
        approval = session.get(ApprovalRequest, approval_id)
        approval.status = ApprovalStatus.executing
        session.add(AutomationExecution(
            tenant_id=approval.tenant_id, approval_request_id=approval.id, attempt=1,
            status="executing", started_at=datetime.now(UTC) - timedelta(minutes=5),
            idempotency_key="stale-attempt",
        ))
        session.commit()
        assert automation.recover_stale_execution(
            session, approval_id, cutoff=datetime.now(UTC) - timedelta(minutes=2)
        )
        assert session.get(ApprovalRequest, approval_id).status == ApprovalStatus.failed
    monkeypatch.setattr(
        automation, "_perform",
        lambda *_: pytest.fail("stale execution must not be replayed"),
    )
    with factory() as session:
        result = automation.execute_approval(session, approval_id)
        assert result["status"] == "failed"


def test_enqueue_failure_is_audited_and_approved_request_is_requeued(
    database, monkeypatch
):
    _, factory = database
    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def session_override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(
        "app.workflows.automation.enqueue_automation",
        lambda _: (_ for _ in ()).throw(ConnectionError("broker unavailable")),
    )
    with TestClient(app) as client:
        request = client.post(
            "/api/approvals",
            headers={"Authorization": "Bearer " + mint_dev_token(1, settings=settings)},
            json={"operation": "stop_vm", "target_resource_id": 1},
        )
        request_id = request.json()["id"]
        response = client.post(
            f"/api/approvals/{request_id}/approve",
            headers={"Authorization": "Bearer " + mint_dev_token(2, settings=settings)},
            json={"comment": "Approved"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "approved"
    with factory() as session:
        assert session.scalar(select(AuditLog).where(
            AuditLog.event_type == "automation.enqueue",
            AuditLog.outcome == "failure",
        )) is not None

    queued = []
    monkeypatch.setattr(
        "app.workflows.automation.enqueue_automation", lambda item_id: queued.append(item_id)
    )
    from app.workflows.automation import recover_automation

    recover_automation.run()
    assert queued == [request_id]


def test_approval_api_enqueues_eagerly_and_lists_tenant_executions(database, monkeypatch):
    _, factory = database
    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def session_override():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setitem(celery_app.conf, "task_always_eager", True)
    monkeypatch.setitem(celery_app.conf, "task_eager_propagates", True)
    headers = {"Authorization": "Bearer " + mint_dev_token(1, settings=settings)}
    with TestClient(app) as client:
        with factory() as session:
            agent_result = TOOLS["request_action_approval"].execute(
                ToolContext(Principal(user_id=1, tenant_id=1, role=Role.operator), session),
                {"operation": "restart_vm", "target_resource_id": 1},
            )
        request_id = agent_result["id"]
        pending = client.get(f"/api/approvals/{request_id}", headers=headers)
        assert pending.status_code == 200 and pending.json()["status"] == "pending"
        assert pending.json()["change_preview"]["operation"] == "restart_vm"
        approved = client.post(
            f"/api/approvals/{request_id}/approve", headers={
                "Authorization": "Bearer " + mint_dev_token(2, settings=settings),
            }, json={"comment": "Approved for Scenario D"},
        )
        assert approved.status_code == 200
        assert client.get(f"/api/approvals/{request_id}", headers=headers).json()["status"] == (
            "succeeded"
        )
        executions = client.get("/api/automation/executions", headers=headers)
        assert executions.status_code == 200
        assert len(executions.json()) == 1
        execution_id = executions.json()[0]["id"]
        assert client.get(
            f"/api/automation/executions/{execution_id}", headers=headers
        ).json()["status"] == "succeeded"
        viewer_headers = {
            "Authorization": "Bearer " + mint_dev_token(3, settings=settings),
        }
        assert client.get(
            "/api/automation/executions", headers=viewer_headers
        ).status_code == 403
        cross_tenant = {
            "Authorization": "Bearer " + mint_dev_token(4, settings=settings),
        }
        assert client.get(
            f"/api/automation/executions/{execution_id}", headers=cross_tenant
        ).status_code == 404

    duplicate = run_automation.delay(request_id).get()
    assert duplicate["status"] == "succeeded"
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(AutomationExecution)) == 1
        actions = session.scalars(select(AuditLog.action).where(
            AuditLog.event_type.in_(["approval.decision", "automation.execution"])
        )).all()
        assert "approved" in actions and "succeeded" in actions
