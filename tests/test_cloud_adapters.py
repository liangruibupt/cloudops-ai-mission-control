from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, insert
from sqlalchemy.orm import Session

from app.cloud import CloudAdapter, get_cloud_adapter
from app.persistence.base import Base
from app.persistence.models import (
    ActivityEvent,
    CloudAccount,
    Incident,
    IncidentResource,
    MetricSample,
    Provider,
    Resource,
    Tenant,
)
from app.simulation import generate
from app.simulation.generator import DEALLOCATION_TIME


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    data = generate(42)
    with Session(engine) as session:
        for model in (
            Tenant,
            CloudAccount,
            Resource,
            ActivityEvent,
            MetricSample,
            Incident,
            IncidentResource,
        ):
            rows = [
                {
                    key: datetime.fromisoformat(value)
                    if key in {"last_synced_at", "timestamp", "detected_at"} and value
                    else value
                    for key, value in row.items()
                }
                for row in data[model.__tablename__]
            ]
            session.execute(insert(model), rows)
        session.commit()
        yield session
    engine.dispose()


@pytest.fixture(params=list(Provider))
def adapter(request, session):
    return get_cloud_adapter(request.param, session, tenant_id=1)


def test_cloud_adapter_contract(adapter, session):
    assert isinstance(adapter, CloudAdapter)
    resources = adapter.list_resources()
    assert len(resources) == 50
    assert all(r.tenant_id == 1 and r.provider == adapter.provider for r in resources)
    assert adapter.get_resource(resources[0].id) is resources[0]
    other_tenant = session.query(Resource).filter_by(tenant_id=2).first()
    other_provider = session.query(Resource).filter(
        Resource.tenant_id == 1, Resource.provider != adapter.provider
    ).first()
    for resource in (other_tenant, other_provider):
        assert adapter.get_resource(resource.id) is None
        assert adapter.query_activity_logs(resource.id) == []
        assert adapter.query_metrics(resource.id) == []
    assert adapter.get_resource(-1) is None
    resource_ids = {r.id for r in resources}
    events = adapter.query_activity_logs()
    metrics = adapter.query_metrics()
    assert events and metrics
    assert all(e.tenant_id == 1 and e.resource_id in resource_ids for e in events)
    assert all(m.tenant_id == 1 and m.resource_id in resource_ids for m in metrics)
    metric = metrics[0]
    assert all(
        m.resource_id == metric.resource_id and m.metric_name == metric.metric_name
        and m.timestamp == metric.timestamp
        for m in adapter.query_metrics(
            metric.resource_id, metric.metric_name, metric.timestamp, metric.timestamp
        )
    )
    assert adapter.query_metrics(metric_name="nonexistent") == []


def test_cloud_adapter_deallocation_evidence(session):
    adapter = get_cloud_adapter("azure", session, 1)
    events = adapter.query_activity_logs(
        resource_id=1,
        start=DEALLOCATION_TIME,
        end=DEALLOCATION_TIME + timedelta(minutes=1),
    )
    assert len(events) == 2
    assert all(e.operation.endswith("/deallocate/action") for e in events)
    assert events[0].correlation_id == events[1].correlation_id
    assert [e.payload["status"] for e in events] == ["started", "succeeded"]
    samples = adapter.query_metrics(
        1, "cpu_percent", DEALLOCATION_TIME - timedelta(minutes=5),
        DEALLOCATION_TIME + timedelta(minutes=5)
    )
    assert [sample.value for sample in samples] == [35.0, 0.0]
    assert get_cloud_adapter("aws", session, 1).query_activity_logs(1) == []
    assert get_cloud_adapter("azure", session, 2).query_activity_logs(1) == []


def test_cloud_adapter_rejects_mismatched_event_tenant(session):
    session.add(
        ActivityEvent(
            tenant_id=1,
            resource_id=101,
            correlation_id="mismatch",
            caller="synthetic",
            operation="test",
            timestamp=DEALLOCATION_TIME,
            payload={},
        )
    )
    session.add(
        MetricSample(
            tenant_id=1, resource_id=101, metric_name="mismatch",
            timestamp=DEALLOCATION_TIME, value=1,
        )
    )
    session.flush()
    adapter = get_cloud_adapter("azure", session, 1)
    assert all(e.correlation_id != "mismatch" for e in adapter.query_activity_logs())
    assert adapter.query_metrics(metric_name="mismatch") == []


def test_cloud_adapter_rejects_unknown_provider(session):
    with pytest.raises(ValueError):
        get_cloud_adapter("unknown", session, 1)
