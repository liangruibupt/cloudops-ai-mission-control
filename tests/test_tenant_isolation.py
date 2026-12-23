import asyncio
import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.ai.tools import TOOLS, ToolContext
from app.api.investigations import tenant_events
from app.auth.dependencies import Principal
from app.auth.dev import mint_dev_token
from app.core.config import Settings, get_settings
from app.main import create_app
from app.persistence.base import Base
from app.persistence.models import (
    ActivityEvent,
    ApprovalOperation,
    ApprovalRequest,
    ApprovalSource,
    ApprovalStatus,
    AuditLog,
    AutomationExecution,
    CloudAccount,
    EvidenceItem,
    Incident,
    IncidentEvent,
    IncidentResource,
    Investigation,
    InvestigationNote,
    InvestigationStep,
    MetricSample,
    Provider,
    Resource,
    Role,
    Tenant,
    User,
)
from app.persistence.session import get_session

WHEN = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def tenants(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'isolation.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        for tenant_id in (1, 2):
            session.add_all([
                Tenant(id=tenant_id, name=f"tenant-{tenant_id}"),
                User(id=tenant_id, tenant_id=tenant_id, role=Role.admin),
                CloudAccount(id=tenant_id, tenant_id=tenant_id, provider=Provider.azure),
                Resource(
                    id=tenant_id, tenant_id=tenant_id, cloud_account_id=tenant_id,
                    provider=Provider.azure, resource_type="vm", region="test", state="running",
                    tags={"name": f"resource-{tenant_id}"},
                ),
                ActivityEvent(
                    id=tenant_id, tenant_id=tenant_id, resource_id=tenant_id,
                    caller="operator", correlation_id=f"run-{tenant_id}", operation="stop",
                    timestamp=WHEN, payload={},
                ),
                MetricSample(
                    id=tenant_id, tenant_id=tenant_id, resource_id=tenant_id,
                    metric_name="cpu", timestamp=WHEN, value=10,
                ),
                Incident(
                    id=tenant_id, tenant_id=tenant_id, severity="high", status="open",
                    detected_at=WHEN, summary=f"incident-{tenant_id}",
                    recommended_remediation="Review",
                ),
                IncidentResource(
                    tenant_id=tenant_id, incident_id=tenant_id, resource_id=tenant_id,
                ),
                Investigation(
                    id=tenant_id, tenant_id=tenant_id, created_by=tenant_id,
                    incident_id=tenant_id, question=f"question-{tenant_id}",
                    status="queued", progress=0, provider="mock",
                ),
                InvestigationStep(
                    tenant_id=tenant_id, investigation_id=tenant_id, sequence=1, kind="tool",
                    tool_name="lookup", arguments={"private": f"tenant-{tenant_id}"},
                    result_summary=f"tenant-{tenant_id}", cited_evidence_ids=[],
                ),
                ApprovalRequest(
                    id=tenant_id, tenant_id=tenant_id, requester_user_id=tenant_id,
                    source=ApprovalSource.user, operation=ApprovalOperation.stop_vm,
                    target_resource_id=tenant_id, params={}, change_preview={},
                    status=ApprovalStatus.pending, expires_at=datetime.now(UTC) + timedelta(days=1),
                    idempotency_key=f"approval-{tenant_id}",
                ),
                AutomationExecution(
                    id=tenant_id, tenant_id=tenant_id, approval_request_id=tenant_id,
                    attempt=1, status="succeeded", started_at=WHEN,
                    idempotency_key=f"execution-{tenant_id}",
                ),
                AuditLog(
                    id=tenant_id, tenant_id=tenant_id, actor_user_id=tenant_id,
                    event_type=f"seed-{tenant_id}", action="read", resource_type="resource",
                    resource_id=str(tenant_id), outcome="success", details={},
                ),
            ])
        session.commit()

    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    headers = {
        tenant_id: {"Authorization": "Bearer " + mint_dev_token(tenant_id, settings=settings)}
        for tenant_id in (1, 2)
    }
    with TestClient(app) as client:
        yield client, headers, factory, engine
    engine.dispose()


@pytest.mark.parametrize("path", [
    "/api/v1/resources/{}",
    "/api/v1/resources/{}/activity",
    "/api/v1/resources/{}/relationships",
    "/api/v1/incidents/{}",
    "/api/investigations/{}",
    "/api/investigations/{}/events",
    "/api/approvals/{}",
    "/api/automation/executions/{}",
])
def test_direct_access_hides_foreign_existence(tenants, path):
    client, headers, _, _ = tenants
    foreign = client.get(path.format(2), headers=headers[1])
    missing = client.get(path.format(999), headers=headers[1])
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()
    if not path.endswith("/events"):
        assert client.get(path.format(2), headers=headers[2]).status_code == 200


@pytest.mark.parametrize("path,wrapped", [
    ("/api/v1/resources", True),
    ("/api/v1/incidents", True),
    ("/api/investigations", False),
    ("/api/approvals", False),
    ("/api/automation/executions", False),
    ("/api/audit-logs", True),
])
def test_lists_ignore_foreign_tenant_selector(tenants, path, wrapped):
    client, headers, _, _ = tenants
    for tenant_id in (1, 2):
        params = {"tenant_id": 3 - tenant_id}
        if path == "/api/audit-logs":
            params["event_type"] = f"seed-{tenant_id}"
        response = client.get(path, params=params, headers=headers[tenant_id])
        assert response.status_code == 200
        items = response.json()["items"] if wrapped else response.json()
        assert {item["id"] for item in items} == {tenant_id}


@pytest.mark.parametrize("path,params,wrapped", [
    ("/api/v1/resources", {"q": "resource-2"}, True),
    ("/api/v1/incidents", {"resource_id": 2}, True),
    ("/api/automation/executions", {"approval_request_id": 2}, False),
    ("/api/audit-logs", {"actor": 2, "event_type": "seed-2"}, True),
])
def test_foreign_filters_return_no_results(tenants, path, params, wrapped):
    client, headers, _, _ = tenants
    response = client.get(path, params=params, headers=headers[1])
    assert response.status_code == 200
    assert (response.json()["items"] if wrapped else response.json()) == []
    own = client.get(path, params=params, headers=headers[2])
    assert own.status_code == 200
    assert [item["id"] for item in (own.json()["items"] if wrapped else own.json())] == [2]


@pytest.mark.parametrize("path", [
    "/api/v1/resources/{}",
    "/api/automation/executions/{}",
    "/api/audit-logs/{}",
])
def test_read_only_entities_cannot_be_modified_by_id(tenants, path):
    client, headers, _, _ = tenants
    foreign = client.patch(path.format(2), json={}, headers=headers[1])
    missing = client.patch(path.format(999), json={}, headers=headers[1])
    assert foreign.status_code in (404, 405)
    assert foreign.status_code == missing.status_code
    assert foreign.json() == missing.json()


def test_audit_log_has_no_direct_read_endpoint(tenants):
    client, headers, _, _ = tenants
    for item_id in (1, 2, 999):
        assert client.get(f"/api/audit-logs/{item_id}", headers=headers[1]).status_code == 404


@pytest.mark.parametrize("method,path,body", [
    ("post", "/api/v1/incidents/2/notes", {"text": "foreign note"}),
    ("patch", "/api/v1/incidents/2/status", {"status": "closed"}),
    ("post", "/api/v1/incidents/2/investigate", {
        "resource_id": 2, "when": WHEN.isoformat(),
    }),
    ("post", "/api/investigations/2/cancel", None),
    ("post", "/api/approvals/2/approve", {"comment": "approve"}),
    ("post", "/api/approvals/2/reject", {"comment": "reject"}),
])
def test_foreign_mutations_are_not_found_and_have_no_effect(tenants, method, path, body):
    client, headers, factory, _ = tenants
    response = client.request(method, path, json=body, headers=headers[1])
    missing = client.request(method, path.replace("/2/", "/999/"), json=body, headers=headers[1])
    assert response.status_code == missing.status_code == 404
    assert response.json() == missing.json()
    with factory() as session:
        assert session.get(Incident, 2).status == "open"
        assert session.scalar(select(func.count()).select_from(InvestigationNote)) == 0
        assert session.scalar(select(func.count()).select_from(EvidenceItem)) == 0
        assert session.scalar(select(func.count()).select_from(IncidentEvent)) == 0
        assert session.scalar(select(func.count()).select_from(Investigation)) == 2
        investigation = session.get(Investigation, 2)
        assert investigation.status == "queued" and not investigation.cancel_requested
        approval = session.get(ApprovalRequest, 2)
        assert approval.status == ApprovalStatus.pending and approval.decided_by_user_id is None
        assert session.scalar(select(func.count()).select_from(AutomationExecution)) == 2


@pytest.mark.parametrize("path,body", [
    ("/api/v1/incidents", {
        "severity": "high", "status": "open", "detected_at": WHEN.isoformat(),
        "summary": "new", "resource_ids": [1, 2],
    }),
    ("/api/investigations", {"question": "new", "incident_id": 2}),
    ("/api/approvals", {"operation": "stop_vm", "target_resource_id": 2}),
    ("/api/approvals", {"operation": "stop_vm", "target_resource_id": 1, "investigation_id": 2}),
    ("/api/approvals", {"operation": "generate_report", "params": {"incident_id": 2}}),
])
def test_create_rejects_foreign_references(tenants, path, body):
    client, headers, factory, _ = tenants
    assert client.post(path, json=body, headers=headers[1]).status_code == 404
    with factory() as session:
        for model in (Incident, Investigation, ApprovalRequest):
            assert session.scalar(select(func.count()).select_from(model)) == 2


def test_foreign_resource_cannot_be_used_in_own_incident_investigation(tenants):
    client, headers, _, _ = tenants
    response = client.post(
        "/api/v1/incidents/1/investigate", headers=headers[1],
        json={"resource_id": 2, "when": WHEN.isoformat()},
    )
    assert response.status_code == 404


def test_investigation_detail_and_stream_exclude_foreign_steps(tenants):
    client, headers, factory, _ = tenants
    with factory() as session:
        session.get(Investigation, 1).status = "completed"
        session.add(InvestigationStep(
            tenant_id=2, investigation_id=1, sequence=2, kind="tool", tool_name="foreign",
            arguments={"private": "foreign"}, result_summary="foreign", cited_evidence_ids=[],
        ))
        session.commit()
    detail = client.get("/api/investigations/1", headers=headers[1])
    assert detail.status_code == 200
    assert [step["sequence"] for step in detail.json()["steps"]] == [1]
    stream = client.get("/api/investigations/1/events", headers=headers[1])
    assert stream.status_code == 200
    assert "id: 1\n" in stream.text and "id: 2\n" not in stream.text
    assert "foreign" not in stream.text


def test_tenant_stream_only_emits_own_investigation(tenants):
    _, _, _, engine = tenants
    principal = Principal(user_id=1, tenant_id=1, role=Role.admin)

    class Connection:
        async def is_disconnected(self):
            return False

    async def consume():
        stream = tenant_events(Connection(), engine, principal, 0.001)
        event = await anext(stream)
        assert json.loads(event.split("data: ", 1)[1])["investigation_id"] == 1
        assert await anext(stream) == ": heartbeat\n\n"
        await stream.aclose()

    asyncio.run(consume())


@pytest.mark.parametrize("name,args", [
    ("get_resource_details", {"resource_id": 2}),
    ("query_activity_logs", {"resource_id": 2}),
    ("query_cloud_metrics", {"resource_id": 2}),
    ("get_incident_history", {"resource_id": 2}),
    ("generate_incident_report", {"incident_id": 2}),
    ("propose_remediation", {"incident_id": 2}),
    ("create_incident", {
        "severity": "high", "status": "open", "detected_at": WHEN.isoformat(),
        "summary": "new", "resource_ids": [1, 2],
    }),
    ("request_action_approval", {"operation": "stop_vm", "target_resource_id": 2}),
    ("request_action_approval", {
        "operation": "stop_vm", "target_resource_id": 1, "investigation_id": 2,
    }),
    ("request_action_approval", {"operation": "generate_report", "params": {"incident_id": 2}}),
])
def test_agent_tools_reject_foreign_references(tenants, name, args):
    _, _, factory, _ = tenants
    with factory() as session:
        context = ToolContext(Principal(user_id=1, tenant_id=1, role=Role.admin), session)
        assert TOOLS[name].execute(context, args)["error"]["code"] == "not_found"
        for model in (Incident, ApprovalRequest, AutomationExecution):
            assert session.scalar(select(func.count()).select_from(model)) == 2
        own_args = deepcopy(args)
        for key in ("resource_id", "incident_id", "target_resource_id", "investigation_id"):
            if own_args.get(key) == 2:
                own_args[key] = 1
        if "resource_ids" in own_args:
            own_args["resource_ids"] = [1]
        if "params" in own_args:
            own_args["params"]["incident_id"] = 1
        assert "error" not in TOOLS[name].execute(context, own_args)


@pytest.mark.parametrize("name", [
    "list_cloud_resources", "query_activity_logs", "query_cloud_metrics", "get_incident_history",
])
def test_agent_list_tools_only_return_own_data(tenants, name):
    _, _, factory, _ = tenants
    with factory() as session:
        context = ToolContext(Principal(user_id=1, tenant_id=1, role=Role.admin), session)
        result = TOOLS[name].execute(context, {})
        assert result["total"] == 1
        assert [item["id"] for item in result["items"]] == [1]
        assert TOOLS[name].execute(context, {"tenant_id": 2})["error"]["code"] == (
            "invalid_arguments"
        )
