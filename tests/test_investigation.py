import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.domain.investigation import investigate_vm_deallocation
from app.persistence.base import Base
from app.persistence.models import (
    ActivityEvent,
    CloudAccount,
    EvidenceItem,
    Incident,
    MetricSample,
    Provider,
    Resource,
    Tenant,
)

WHEN = datetime(2025, 1, 1, 4, 30, tzinfo=UTC)
OPERATION = "Microsoft.Compute/virtualMachines/deallocate/action"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def setup_tenant(session, name="example"):
    tenant = Tenant(name=name)
    account = CloudAccount(tenant=tenant, provider=Provider.azure)
    vm = Resource(
        tenant=tenant, cloud_account=account, provider=Provider.azure,
        resource_type="vm", region="region", state="deallocated", tags={},
    )
    incident = Incident(
        tenant=tenant, severity="high", status="open", detected_at=WHEN, summary="VM",
    )
    session.add_all([vm, incident])
    session.flush()
    return tenant, vm, incident


def add_event(session, tenant, vm, minute, status, caller="operator", correlation="request"):
    event = ActivityEvent(
        tenant_id=tenant.id, resource_id=vm.id, timestamp=WHEN + timedelta(minutes=minute),
        correlation_id=correlation, caller=caller, operation=OPERATION, payload={"status": status},
    )
    session.add(event)
    session.flush()
    return event


def add_metric(session, tenant, vm, minute):
    sample = MetricSample(
        tenant_id=tenant.id, resource_id=vm.id, timestamp=WHEN + timedelta(minutes=minute),
        metric_name="cpu", value=12,
    )
    session.add(sample)
    session.flush()
    return sample


def test_scenario_timeline_and_persistence(session):
    tenant, vm, incident = setup_tenant(session)
    first = add_event(session, tenant, vm, 0, "started")
    last = add_event(session, tenant, vm, 1, "succeeded")
    before = add_metric(session, tenant, vm, -5)
    after = add_metric(session, tenant, vm, 5)

    result = investigate_vm_deallocation(session, tenant.id, vm.id, incident.id, WHEN)

    assert [(entry.kind, entry.source_id) for entry in result.timeline] == [
        ("metric", before.id), ("observation", first.id),
        ("observation", last.id), ("metric", after.id),
    ]
    assert result.caller == "operator"
    assert "may have" in result.hypothesis
    assert result.confidence == "high"
    assert not result.missing_evidence
    assert result.next_steps
    session.commit()
    session.expire_all()
    for entry in result.timeline:
        model = ActivityEvent if entry.kind == "observation" else MetricSample
        assert session.get(model, entry.source_id).tenant_id == tenant.id
    assert len(incident.evidence) == 4
    assert {link.event_id for link in incident.event_links} == {first.id, last.id}
    assert incident.resource_links[0].resource_id == vm.id
    assert incident.root_cause_hypothesis == result.hypothesis
    assert incident.hypothesis_confidence == result.confidence
    assert incident.recommended_remediation == "\n".join(result.next_steps)
    assert json.loads(incident.notes[0].text)["missing_evidence"] == []

    investigate_vm_deallocation(session, tenant.id, vm.id, incident.id, WHEN)
    assert len(incident.evidence) == 4
    assert len(incident.event_links) == 2
    assert len(incident.resource_links) == 1


def test_missing_evidence_and_no_definitive_cause(session):
    tenant, vm, incident = setup_tenant(session)
    add_event(session, tenant, vm, 0, "started", caller="", correlation="")
    result = investigate_vm_deallocation(session, tenant.id, vm.id, incident.id, WHEN)
    assert result.confidence == "low"
    assert len(result.missing_evidence) == 3
    assert "may have" in result.hypothesis
    assert result.caller is None

    other = Incident(tenant=tenant, severity="low", status="open", detected_at=WHEN, summary="x")
    session.add(other)
    session.flush()
    result = investigate_vm_deallocation(session, tenant.id, vm.id, other.id, WHEN + timedelta(days=1))
    assert result.hypothesis is None
    assert result.timeline == ()
    assert result.confidence == "low"


def test_medium_confidence_and_contradiction(session):
    tenant, vm, incident = setup_tenant(session)
    add_event(session, tenant, vm, 0, "succeeded")
    result = investigate_vm_deallocation(session, tenant.id, vm.id, incident.id, WHEN)
    assert result.confidence == "medium"
    add_event(session, tenant, vm, 1, "failed")
    result = investigate_vm_deallocation(session, tenant.id, vm.id, incident.id, WHEN)
    assert result.confidence == "low"
    assert any("Conflicting" in gap for gap in result.missing_evidence)
    assert result.hypothesis is None


@pytest.mark.parametrize(
    ("second_caller", "second_correlation"),
    [("different", "request"), ("operator", "another")],
)
def test_conflicting_callers_or_correlation_ids(session, second_caller, second_correlation):
    tenant, vm, incident = setup_tenant(session)
    add_event(session, tenant, vm, 0, "started")
    add_event(session, tenant, vm, 1, "succeeded", second_caller, second_correlation)
    add_metric(session, tenant, vm, -1)
    add_metric(session, tenant, vm, 1)
    result = investigate_vm_deallocation(session, tenant.id, vm.id, incident.id, WHEN)
    assert result.confidence == "low"
    assert result.hypothesis is None
    assert any("Conflicting" in gap for gap in result.missing_evidence)


def test_failed_request_without_correlation_is_not_a_cause(session):
    tenant, vm, incident = setup_tenant(session)
    add_event(session, tenant, vm, 0, "failed", correlation="")
    result = investigate_vm_deallocation(session, tenant.id, vm.id, incident.id, WHEN)
    assert result.hypothesis is None
    assert any("Conflicting" in gap for gap in result.missing_evidence)


def test_tenant_isolation_and_related_events(session):
    tenant, vm, incident = setup_tenant(session)
    other, other_vm, other_incident = setup_tenant(session, "other")
    add_event(session, tenant, vm, 0, "started")
    add_event(session, tenant, vm, 1, "succeeded")
    add_metric(session, tenant, vm, -1)
    add_metric(session, tenant, vm, 1)
    foreign = add_event(session, other, other_vm, 1, "failed", caller="different")
    add_metric(session, other, other_vm, -1)
    with pytest.raises(ValueError):
        investigate_vm_deallocation(session, tenant.id, other_vm.id, incident.id, WHEN)
    with pytest.raises(ValueError):
        investigate_vm_deallocation(session, tenant.id, vm.id, other_incident.id, WHEN)

    result = investigate_vm_deallocation(session, tenant.id, vm.id, incident.id, WHEN)
    assert all(entry.source_id != foreign.id for entry in result.timeline
               if entry.kind == "observation")
    assert result.confidence == "high"
    assert all(item.tenant_id == tenant.id for item in session.scalars(select(EvidenceItem)))


def test_all_pages_and_same_correlation_on_other_resource(session):
    tenant, vm, incident = setup_tenant(session)
    account = vm.cloud_account
    related = Resource(
        tenant=tenant, cloud_account=account, provider=Provider.azure,
        resource_type="disk", region="region", state="active", tags={},
    )
    session.add(related)
    session.flush()
    first = add_event(session, tenant, vm, 0, "started")
    related_event = add_event(session, tenant, related, 1, "succeeded")
    for _ in range(205):
        add_metric(session, tenant, vm, -1)
    result = investigate_vm_deallocation(session, tenant.id, vm.id, incident.id, WHEN)
    assert len(result.timeline) == 207
    assert {first.id, related_event.id} <= {
        entry.source_id for entry in result.timeline if entry.kind == "observation"
    }
