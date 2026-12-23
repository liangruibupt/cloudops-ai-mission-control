import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.ai.tools import TOOLS, ToolContext, get_tool_definitions
from app.auth.dependencies import Principal
from app.persistence.base import Base
from app.persistence.models import (
    ActivityEvent,
    ApprovalRequest,
    ApprovalSource,
    AutomationExecution,
    CloudAccount,
    EvidenceItem,
    Incident,
    IncidentEvent,
    IncidentResource,
    MetricSample,
    Provider,
    Resource,
    Role,
    Tenant,
    User,
)

WHEN = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def contexts():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        for tenant_id in (1, 2):
            session.add(Tenant(id=tenant_id, name=f"tenant-{tenant_id}"))
            session.add(User(id=tenant_id, tenant_id=tenant_id, role=Role.operator))
            session.add(CloudAccount(id=tenant_id, tenant_id=tenant_id, provider=Provider.azure))
            session.add(Resource(
                id=tenant_id, tenant_id=tenant_id, cloud_account_id=tenant_id,
                provider=Provider.azure, resource_type="vm", region="test", state="running",
                tags={"name": "example"},
            ))
            session.add(ActivityEvent(
                id=tenant_id, tenant_id=tenant_id, resource_id=tenant_id, caller="operator",
                correlation_id="run", operation="stop", timestamp=WHEN, payload={},
            ))
            session.add(MetricSample(
                id=tenant_id, tenant_id=tenant_id, resource_id=tenant_id, metric_name="cpu",
                timestamp=WHEN, value=10,
            ))
            session.add(Incident(
                id=tenant_id, tenant_id=tenant_id, severity="high", status="open",
                detected_at=WHEN, summary="incident", recommended_remediation="Review logs",
            ))
            session.add(IncidentResource(
                tenant_id=tenant_id, incident_id=tenant_id, resource_id=tenant_id
            ))
            session.add(IncidentEvent(
                tenant_id=tenant_id, incident_id=tenant_id, event_id=tenant_id
            ))
            session.add(EvidenceItem(
                tenant_id=tenant_id, incident_id=tenant_id, kind="metric",
                metric_sample_id=tenant_id, description="CPU sample",
            ))
        session.commit()
        yield {
            role: ToolContext(Principal(user_id=1, tenant_id=1, role=role), session)
            for role in Role
        }
    engine.dispose()


def execute(contexts, name, args, role=Role.viewer):
    return TOOLS[name].execute(contexts[role], args)


def test_definitions():
    definitions = get_tool_definitions()
    assert len(definitions) == len(TOOLS) == 9
    assert {item["name"] for item in definitions} == set(TOOLS)
    for item in definitions:
        assert set(item) == {"name", "description", "input_schema"}
        assert item["description"]
        schema = item["input_schema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert set(schema.get("required", [])) <= set(schema["properties"])
        json.dumps(schema)


def test_read_tools_and_evidence(contexts):
    assert execute(contexts, "list_cloud_resources", {})["items"][0]["id"] == 1
    assert execute(contexts, "get_resource_details", {"resource_id": 1})["id"] == 1
    events = execute(contexts, "query_activity_logs", {"resource_id": 1})
    assert events["total"] == 1 and events["items"][0]["id"] == 1
    metrics = execute(contexts, "query_cloud_metrics", {"metric_name": "cpu"})
    assert metrics["total"] == 1 and metrics["items"][0]["id"] == 1
    assert execute(contexts, "get_incident_history", {})["items"][0]["id"] == 1
    report = execute(contexts, "generate_incident_report", {"incident_id": 1})
    assert report["resource_ids"] == [1]
    assert report["related_events"][0]["id"] == 1
    assert report["evidence"][0]["metric_sample_id"] == 1
    result = execute(contexts, "propose_remediation", {"incident_id": 1}, Role.operator)
    assert result["recommended_remediation"] == "Review logs"
    assert result["evidence"][0]["metric_sample_id"] == 1


def test_create_and_pending_approval(contexts):
    created = execute(contexts, "create_incident", {
        "severity": "high", "status": "open", "detected_at": WHEN.isoformat(),
        "summary": "new incident", "resource_ids": [1],
    }, Role.operator)
    assert created["id"] and created["resource_ids"] == [1]
    approval = execute(contexts, "request_action_approval", {
        "operation": "restart_vm", "target_resource_id": 1,
    }, Role.operator)
    assert approval["status"] == "pending"
    session = contexts[Role.operator].session
    request = session.get(ApprovalRequest, approval["id"])
    assert request.tenant_id == 1 and request.requester_user_id == 1
    assert request.source == ApprovalSource.agent
    assert request.change_preview["change"]["effect"] == "restart"
    assert session.scalar(select(AutomationExecution)) is None
    assert session.get(Resource, 1).state == "running"
    assert session.scalar(select(ActivityEvent).where(ActivityEvent.id == 1)).operation == "stop"


@pytest.mark.parametrize("role", [Role.operator, Role.admin])
def test_writer_roles(contexts, role):
    result = execute(contexts, "request_action_approval", {
        "operation": "restart_vm", "target_resource_id": 1,
    }, role)
    assert result["status"] == "pending"


@pytest.mark.parametrize("name,args", [
    ("create_incident", {}),
    ("propose_remediation", {"incident_id": 1}),
    ("request_action_approval", {"operation": "restart_vm", "target_resource_id": 1}),
])
def test_viewer_denied_writes(contexts, name, args):
    assert execute(contexts, name, args)["error"]["code"] == "forbidden"


@pytest.mark.parametrize("name,args,role", [
    ("get_resource_details", {"resource_id": 2}, Role.viewer),
    ("query_activity_logs", {"resource_id": 2}, Role.viewer),
    ("query_cloud_metrics", {"resource_id": 2}, Role.viewer),
    ("get_incident_history", {"resource_id": 2}, Role.viewer),
    ("generate_incident_report", {"incident_id": 2}, Role.viewer),
    ("propose_remediation", {"incident_id": 2}, Role.operator),
    ("request_action_approval", {"operation": "stop_vm", "target_resource_id": 2}, Role.operator),
    ("create_incident", {
        "severity": "high", "status": "open", "detected_at": WHEN.isoformat(),
        "summary": "test", "resource_ids": [2],
    }, Role.operator),
])
def test_foreign_data_hidden(contexts, name, args, role):
    assert execute(contexts, name, args, role)["error"]["code"] == "not_found"


@pytest.mark.parametrize("name,args", [
    ("get_resource_details", {}),
    ("get_resource_details", {"resource_id": "1"}),
    ("get_resource_details", {"resource_id": 1, "tenant_id": 2}),
    ("query_activity_logs", {"page_size": 101}),
    ("query_cloud_metrics", {"start": "2026-01-02T00:00:00Z", "end": WHEN.isoformat()}),
    ("get_incident_history", {"start": "not a date"}),
    ("create_incident", {"resource_ids": [1]}),
    ("request_action_approval", {"operation": "invalid", "target_resource_id": 1}),
])
def test_invalid_arguments(contexts, name, args):
    assert execute(contexts, name, args, Role.operator)["error"]["code"] == "invalid_arguments"


def test_missing_remediation(contexts):
    contexts[Role.operator].session.get(Incident, 1).recommended_remediation = None
    result = execute(contexts, "propose_remediation", {"incident_id": 1}, Role.operator)
    assert result["error"]["code"] == "missing_data"
