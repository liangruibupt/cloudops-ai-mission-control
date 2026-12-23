from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth.dev import mint_dev_token
from app.core.config import Settings, get_settings
from app.domain.approvals import expire_pending, transition
from app.main import create_app
from app.persistence.base import Base
from app.persistence.models import (
    ApprovalRequest,
    ApprovalStatus,
    AuditLog,
    CloudAccount,
    Incident,
    Provider,
    Resource,
    Role,
    Tenant,
    User,
)
from app.persistence.session import get_session


@pytest.fixture
def api():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([
            Tenant(id=1, name="first"), Tenant(id=2, name="second"),
            User(id=1, tenant_id=1, role=Role.operator),
            User(id=2, tenant_id=1, role=Role.admin),
            User(id=3, tenant_id=1, role=Role.viewer),
            User(id=4, tenant_id=1, role=Role.admin),
            User(id=5, tenant_id=2, role=Role.admin),
            CloudAccount(id=1, tenant_id=1, provider=Provider.azure),
            CloudAccount(id=2, tenant_id=2, provider=Provider.aws),
            Resource(id=1, tenant_id=1, cloud_account_id=1, provider=Provider.azure,
                     resource_type="vm", region="test", state="running", tags={"name": "vm"}),
            Resource(id=2, tenant_id=2, cloud_account_id=2, provider=Provider.aws,
                     resource_type="vm", region="test", state="stopped", tags={}),
            Incident(id=1, tenant_id=1, severity="high", status="open",
                     detected_at=datetime.now(UTC), summary="incident"),
        ])
        session.commit()
    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        def headers(user_id):
            return {"Authorization": "Bearer " + mint_dev_token(user_id, settings=settings)}

        yield client, headers, engine
    engine.dispose()


@pytest.mark.parametrize(("payload", "before", "after"), [
    ({"operation": "start_vm", "target_resource_id": 1}, "running", "running"),
    ({"operation": "stop_vm", "target_resource_id": 1}, "running", "stopped"),
    ({"operation": "restart_vm", "target_resource_id": 1}, "running", "running"),
    ({"operation": "add_tag", "target_resource_id": 1,
      "params": {"key": "team", "value": "ops"}}, {"name": "vm"},
     {"name": "vm", "team": "ops"}),
    ({"operation": "create_incident", "params": {
        "severity": "high", "status": "open", "detected_at": "2026-01-01T00:00:00Z",
        "summary": "new incident", "resource_ids": [1],
    }}, None, {"severity": "high", "status": "open", "detected_at": "2026-01-01T00:00:00Z",
               "summary": "new incident", "resource_ids": [1], "synthetic": False}),
    ({"operation": "generate_report", "params": {"incident_id": 1}}, None, "incident report"),
])
def test_previews(api, payload, before, after):
    client, headers, _ = api
    response = client.post("/api/approvals", headers=headers(1), json=payload)
    assert response.status_code == 201, response.text
    item = response.json()
    assert item["source"] == "user" and item["status"] == "pending"
    preview = item["change_preview"]
    assert preview["operation"] == payload["operation"]
    assert preview["target"]
    assert preview["change"]["before"] == before
    assert preview["change"]["after"] == after


def test_decisions_roles_self_approval_audit_and_terminal_state(api):
    client, headers, engine = api
    payload = {"operation": "stop_vm", "target_resource_id": 1}
    assert client.post("/api/approvals", headers=headers(3), json=payload).status_code == 403
    request_id = client.post("/api/approvals", headers=headers(2), json=payload).json()["id"]
    path = f"/api/approvals/{request_id}"
    for user in (1, 3):
        assert client.post(path + "/approve", headers=headers(user),
                           json={"comment": "yes"}).status_code == 403
    assert client.post(path + "/approve", headers=headers(2),
                       json={"comment": "self"}).status_code == 403
    assert client.post(path + "/reject", headers=headers(4),
                       json={"comment": " "}).status_code == 422
    result = client.post(path + "/reject", headers=headers(4), json={"comment": "not safe"})
    assert result.status_code == 200 and result.json()["status"] == "rejected"
    assert client.post(path + "/approve", headers=headers(4),
                       json={"comment": "later"}).status_code == 409
    assert client.get(path, headers=headers(5)).status_code == 404
    assert client.get("/api/approvals", headers=headers(5)).json() == []
    assert client.get("/api/approvals?status=rejected", headers=headers(3)).json()[0]["id"] == request_id
    with Session(engine) as session:
        entries = session.scalars(select(AuditLog).where(AuditLog.event_type == "approval.decision")).all()
        assert len(entries) == 1
        assert (entries[0].actor_user_id, entries[0].action, entries[0].resource_id) == (
            4, "rejected", str(request_id)
        )
        assert entries[0].details["comment"] == "not safe"
        assert session.get(Resource, 1).state == "running"


def test_expiry_and_state_machine(api):
    client, headers, engine = api
    payload = {"operation": "stop_vm", "target_resource_id": 1}
    first = client.post("/api/approvals", headers=headers(1), json=payload).json()["id"]
    second = client.post("/api/approvals", headers=headers(1), json=payload).json()["id"]
    with Session(engine) as session:
        session.get(ApprovalRequest, first).expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
    assert client.post(f"/api/approvals/{first}/approve", headers=headers(2),
                       json={"comment": "yes"}).status_code == 409
    assert client.get(f"/api/approvals/{first}", headers=headers(1)).json()["status"] == "expired"
    result = client.post(f"/api/approvals/{second}/approve", headers=headers(2),
                         json={"comment": "approved"})
    assert result.status_code == 200 and result.json()["status"] == "approved"
    with Session(engine) as session:
        item = session.get(ApprovalRequest, second)
        with pytest.raises(ValueError):
            transition(session, item, ApprovalStatus.succeeded)
        transition(session, item, ApprovalStatus.executing)
        transition(session, item, ApprovalStatus.succeeded)
        with pytest.raises(ValueError):
            transition(session, item, ApprovalStatus.rejected)
        assert expire_pending(session) == 0
        assert session.scalar(select(AuditLog).where(
            AuditLog.event_type == "approval.decision", AuditLog.action == "approved"
        )) is not None


def test_invalid_and_cross_tenant_targets(api):
    client, headers, engine = api
    for payload in [
        {"operation": "stop_vm", "target_resource_id": 2},
        {"operation": "create_incident", "params": {
            "severity": "high", "status": "open", "detected_at": "2026-01-01T00:00:00Z",
            "summary": "incident", "resource_ids": [2],
        }},
        {"operation": "generate_report", "params": {"incident_id": 99}},
    ]:
        assert client.post("/api/approvals", headers=headers(1), json=payload).status_code == 404
    for payload in [
        {"operation": "stop_vm"},
        {"operation": "add_tag", "target_resource_id": 1, "params": {}},
        {"operation": "stop_vm", "target_resource_id": 1, "params": {"ignored": True}},
        {"operation": "stop_vm", "target_resource_id": 1,
         "expires_at": "2020-01-01T00:00:00Z"},
    ]:
        assert client.post("/api/approvals", headers=headers(1), json=payload).status_code == 422
    with Session(engine) as session:
        session.get(Resource, 1).resource_type = "managed_disk"
        session.commit()
    response = client.post("/api/approvals", headers=headers(1),
                           json={"operation": "stop_vm", "target_resource_id": 1})
    assert response.status_code == 422


def test_azure_stop_preview_uses_deallocated(api, monkeypatch):
    client, headers, _ = api
    monkeypatch.setattr("app.domain.approvals.get_settings",
                        lambda: Settings(cloud_provider="azure"))
    response = client.post("/api/approvals", headers=headers(1),
                           json={"operation": "stop_vm", "target_resource_id": 1})
    assert response.status_code == 201
    assert response.json()["change_preview"]["change"]["after"] == "deallocated"
