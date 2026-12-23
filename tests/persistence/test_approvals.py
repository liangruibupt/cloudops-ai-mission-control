import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.persistence.base import Base
from app.persistence.models import (
    ApprovalOperation,
    ApprovalRequest,
    ApprovalSource,
    ApprovalStatus,
    AuditLog,
    AutomationExecution,
    Incident,
    InvestigationNote,
    Role,
    Tenant,
    User,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_approval_and_execution_models(engine):
    now = datetime.now(UTC)
    with Session(engine) as session:
        session.add_all([Tenant(id=1, name="first"), User(id=1, tenant_id=1, role=Role.admin)])
        session.flush()
        session.add(Incident(id=1, tenant_id=1, severity="low", status="open",
                             detected_at=now, summary="test"))
        session.flush()
        session.add(InvestigationNote(id=1, tenant_id=1, incident_id=1, author="1",
                                      timestamp=now, text='{"type":"approval_request"}'))
        session.flush()
        request = ApprovalRequest(
            tenant_id=1, requester_user_id=1, source=ApprovalSource.agent,
            investigation_note_id=1, operation=ApprovalOperation.restart_vm,
            params={"force": False}, change_preview={"before": "running", "after": "running"},
            expires_at=now + timedelta(hours=1), idempotency_key="request-1",
        )
        session.add(request)
        session.flush()
        session.add(AutomationExecution(
            tenant_id=1, approval_request_id=request.id, attempt=1, status="succeeded",
            started_at=now, result={"ok": True}, compensation_status="not_needed",
            compensation_result={"performed": False}, idempotency_key="execution-1",
        ))
        session.commit()
        assert request.status == ApprovalStatus.pending
        assert request.created_at and request.updated_at
        assert session.query(AutomationExecution).one().result == {"ok": True}
        assert session.get(InvestigationNote, 1).text == '{"type":"approval_request"}'

        session.add(ApprovalRequest(
            tenant_id=1, requester_user_id=1, source=ApprovalSource.user,
            operation=ApprovalOperation.start_vm, expires_at=now, idempotency_key="request-1",
        ))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        session.add(AutomationExecution(
            tenant_id=1, approval_request_id=request.id, attempt=2, status="running",
            started_at=now, idempotency_key="execution-1",
        ))
        with pytest.raises(IntegrityError):
            session.commit()


@pytest.mark.parametrize("model", [ApprovalRequest, AutomationExecution, AuditLog])
def test_tenant_foreign_key_and_index(engine, model):
    table = model.__table__
    inspector = inspect(engine)
    assert any(fk["constrained_columns"] == ["tenant_id"] and fk["referred_table"] == "tenants"
               for fk in inspector.get_foreign_keys(table.name))
    assert any(index["column_names"] == ["tenant_id"]
               for index in inspector.get_indexes(table.name))
    with Session(engine) as session:
        session.add_all([Tenant(id=1, name="test"), User(id=1, tenant_id=1, role=Role.admin)])
        session.flush()
        session.add(ApprovalRequest(
            id=1, tenant_id=1, requester_user_id=1, source=ApprovalSource.user,
            operation=ApprovalOperation.start_vm, expires_at=datetime.now(UTC),
            idempotency_key="existing",
        ))
        session.commit()
    with pytest.raises(IntegrityError), engine.begin() as connection:
        if model is ApprovalRequest:
            values = {"tenant_id": 999, "requester_user_id": 1, "source": "user", "operation": "start_vm",
                          "params": {}, "change_preview": {}, "status": "pending", "expires_at": datetime.now(UTC),
                          "idempotency_key": "key"}
        elif model is AutomationExecution:
            values = {"tenant_id": 999, "approval_request_id": 1, "attempt": 1, "status": "running",
                          "started_at": datetime.now(UTC), "idempotency_key": "key"}
        else:
            values = {"tenant_id": 999, "event_type": "test", "action": "test", "resource_type": "vm",
                          "resource_id": "1", "outcome": "success", "details": {}}
        connection.execute(table.insert().values(**values))


@pytest.mark.parametrize(("column", "value"), [
    ("source", "unknown"), ("operation", "delete_vm"), ("status", "unknown"),
])
def test_approval_enums_are_enforced_by_database(engine, column, value):
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO tenants (id, name) VALUES (1, 'test')"))
        connection.execute(text("INSERT INTO users (id, tenant_id, role) VALUES (1, 1, 'admin')"))
    values = {"source": "user", "operation": "start_vm", "status": "pending"}
    values[column] = value
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO approval_requests (tenant_id, requester_user_id, source, operation, "
            "params, change_preview, status, expires_at, idempotency_key) "
            "VALUES (1, 1, :source, :operation, '{}', '{}', :status, '2025-01-01', 'test')"
        ), values)


@pytest.mark.parametrize("reference", [
    "requester_user_id", "decided_by_user_id", "investigation_id",
    "investigation_note_id", "target_resource_id", "execution", "audit",
])
def test_related_records_must_belong_to_same_tenant(engine, reference):
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO tenants (id, name) VALUES (1, 'one'), (2, 'two')"))
        connection.execute(text(
            "INSERT INTO users (id, tenant_id, role) VALUES (1, 1, 'admin'), (2, 2, 'admin')"
        ))
        connection.execute(text(
            "INSERT INTO cloud_accounts (id, tenant_id, provider) VALUES (2, 2, 'azure')"
        ))
        connection.execute(text(
            "INSERT INTO resources (id, tenant_id, cloud_account_id, provider, resource_type, "
            "region, state, tags) VALUES (2, 2, 2, 'azure', 'vm', 'region', 'running', '{}')"
        ))
        connection.execute(text(
            "INSERT INTO incidents (id, tenant_id, severity, status, detected_at, summary) "
            "VALUES (2, 2, 'low', 'open', '2025-01-01', 'test')"
        ))
        connection.execute(text(
            "INSERT INTO investigation_notes (id, tenant_id, incident_id, author, timestamp, text) "
            "VALUES (2, 2, 2, '2', '2025-01-01', 'test')"
        ))
        connection.execute(text(
            "INSERT INTO investigations (id, tenant_id, created_by, question, status, progress, "
            "provider, cancel_requested) VALUES (2, 2, 2, 'test', 'queued', 0, 'test', 0)"
        ))
        connection.execute(text(
            "INSERT INTO approval_requests (id, tenant_id, requester_user_id, source, operation, "
            "params, change_preview, status, expires_at, idempotency_key) "
            "VALUES (2, 2, 2, 'user', 'start_vm', '{}', '{}', 'pending', '2025-01-01', 'other')"
        ))

    with pytest.raises(IntegrityError, match="FOREIGN KEY"), engine.begin() as connection:
        if reference == "execution":
            connection.execute(AutomationExecution.__table__.insert().values(
                tenant_id=1, approval_request_id=2, attempt=1, status="running",
                started_at=datetime.now(UTC), idempotency_key="test",
            ))
        elif reference == "audit":
            connection.execute(AuditLog.__table__.insert().values(
                tenant_id=1, actor_user_id=2, event_type="test", action="start",
                resource_type="vm", resource_id="1", outcome="ok", details={},
            ))
        else:
            values = {
                "tenant_id": 1, "requester_user_id": 1, "source": "user",
                "operation": "start_vm", "params": {}, "change_preview": {}, "status": "pending",
                "expires_at": datetime.now(UTC), "idempotency_key": "test", reference: 2,
            }
            connection.execute(ApprovalRequest.__table__.insert().values(**values))


@pytest.mark.parametrize("statement", [
    "UPDATE audit_log SET outcome = 'changed' WHERE id = 1",
    "DELETE FROM audit_log WHERE id = 1",
])
def test_audit_guard_rejects_sql_changes(engine, statement):
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO tenants (id, name) VALUES (1, 'test')"))
        connection.execute(AuditLog.__table__.insert().values(
            id=1, tenant_id=1, event_type="test", action="start", resource_type="vm",
            resource_id="1", outcome="success", details={},
        ))
    with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
        connection.execute(text(statement))
    with engine.connect() as connection:
        assert connection.execute(text("SELECT outcome FROM audit_log")).scalar_one() == "success"


def test_upgrade_downgrade_preserves_legacy_notes_and_guards_audit(tmp_path):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    env = {**os.environ, "DATABASE_URL": url}

    def alembic(*args):
        subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), *args],
            cwd=ROOT, env=env, check=True, capture_output=True, text=True,
        )

    alembic("upgrade", "5c92ae470b1f")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO tenants VALUES (1, 'test')"))
        connection.execute(text("INSERT INTO users VALUES (1, 1, 'admin')"))
        connection.execute(text(
            "INSERT INTO incidents (id, tenant_id, severity, status, detected_at, summary) "
            "VALUES (1, 1, 'low', 'open', '2025-01-01', 'test')"
        ))
        connection.execute(text(
            "INSERT INTO investigation_notes (id, tenant_id, incident_id, author, timestamp, text) "
            "VALUES (1, 1, 1, '1', '2025-01-01', 'legacy approval')"
        ))
    alembic("upgrade", "head")
    with engine.begin() as connection:
        assert connection.execute(text("SELECT text FROM investigation_notes")).scalar_one() == (
            "legacy approval"
        )
        connection.execute(text(
            "INSERT INTO audit_log (id, tenant_id, event_type, action, resource_type, "
            "resource_id, outcome, details) VALUES (1, 1, 'test', 'start', 'vm', '1', 'ok', '{}')"
        ))
    for sql in ("UPDATE audit_log SET outcome = 'changed'", "DELETE FROM audit_log"):
        with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
            connection.execute(text(sql))
    alembic("downgrade", "-1")
    with engine.connect() as connection:
        assert "external_id" not in {col["name"] for col in inspect(connection).get_columns("users")}
        assert "audit_log" in inspect(connection).get_table_names()
    alembic("downgrade", "-1")
    with engine.connect() as connection:
        assert "audit_log" not in inspect(connection).get_table_names()
        assert connection.execute(text("SELECT text FROM investigation_notes")).scalar_one() == (
            "legacy approval"
        )
        assert connection.execute(text("SELECT role FROM users")).scalar_one() == "admin"
    alembic("upgrade", "head")
    engine.dispose()
