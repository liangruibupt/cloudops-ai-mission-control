from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth.dev import mint_dev_token
from app.cloud.adapters import ActivityLogFilters, MetricFilters, get_cloud_adapter
from app.cloud.queries import query_activity_logs, query_metrics
from app.core.config import Settings, get_settings
from app.main import create_app
from app.persistence.base import Base
from app.persistence.models import (
    ActivityEvent,
    CloudAccount,
    MetricSample,
    Provider,
    Resource,
    Role,
    Tenant,
    User,
)
from app.persistence.session import get_session

TIME = datetime(2026, 1, 1)


@pytest.fixture
def telemetry():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Tenant(id=1, name="one"), Tenant(id=2, name="two")])
        session.add_all(
            User(id=user_id, tenant_id=tenant, role=role)
            for user_id, tenant, role in (
                (1, 1, Role.viewer), (2, 1, Role.operator), (3, 1, Role.admin),
                (4, 2, Role.viewer),
            )
        )
        for resource_id, tenant, provider in (
            (1, 1, Provider.azure), (2, 1, Provider.aws), (3, 2, Provider.azure)
        ):
            session.add(CloudAccount(id=resource_id, tenant_id=tenant, provider=provider))
            session.add(
                Resource(
                    id=resource_id, tenant_id=tenant, cloud_account_id=resource_id,
                    provider=provider, resource_type="vm", region="test", state="running",
                    tags={}, last_synced_at=TIME,
                )
            )
        for event_id, tenant, resource_id, caller, operation, payload in (
            (1, 1, 1, "alice", "Microsoft.Compute/stop", {"status": "Succeeded"}),
            (2, 1, 2, "bob", "StopInstances", {"eventSource": "ec2.amazonaws.com"}),
            (3, 1, 1, "bob", "Microsoft.Compute/stop", {"status": "Started"}),
            (4, 2, 3, "alice", "Microsoft.Compute/stop", {"status": "Succeeded"}),
            (5, 1, 3, "alice", "mismatch", {}),
            (6, 2, 1, "alice", "mismatch", {}),
        ):
            session.add(
                ActivityEvent(
                    id=event_id, tenant_id=tenant, resource_id=resource_id, caller=caller,
                    operation=operation, timestamp=TIME + timedelta(minutes=event_id),
                    correlation_id="shared" if event_id in (1, 2) else "other", payload=payload,
                )
            )
            session.add(
                MetricSample(
                    id=event_id, tenant_id=tenant, resource_id=resource_id,
                    metric_name="CPUUtilization" if event_id == 2 else "cpu_percent",
                    timestamp=TIME + timedelta(minutes=event_id), value=float(event_id),
                )
            )
        session.commit()

    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client, settings, engine
    engine.dispose()


def headers(settings, user_id=1):
    return {"Authorization": "Bearer " + mint_dev_token(user_id, settings=settings)}


@pytest.mark.parametrize(
    ("provider", "resource", "operation", "caller", "payload", "metric"),
    [
        ("azure", 1, "Microsoft.Compute/stop", "alice", {"status": "Succeeded"}, "cpu_percent"),
        ("aws", 2, "StopInstances", "bob", {"eventSource": "ec2.amazonaws.com"}, "CPUUtilization"),
    ],
)
def test_adapter_contract_and_service(telemetry, provider, resource, operation, caller, payload, metric):
    _, _, engine = telemetry
    with Session(engine) as session:
        adapter = get_cloud_adapter(provider, session, 1)
        event = adapter.query_activity_logs(
            resource_id=resource, start=TIME, end=TIME + timedelta(minutes=2),
            correlation_id="shared", caller=caller, operation=operation,
        )
        assert len(event) == 1
        assert event[0].payload == payload
        assert adapter.query_activity_logs(resource_id=3) == []
        assert adapter.query_activity_logs(correlation_id="missing") == []
        assert adapter.query_activity_logs(caller="missing") == []
        assert adapter.query_activity_logs(operation="missing") == []
        samples = adapter.query_metrics(
            resource, metric, TIME, TIME + timedelta(minutes=2)
        )
        assert len(samples) == 1 and samples[0].value == resource
        assert adapter.query_metrics(resource_id=3) == []
        events, count = query_activity_logs(
            session, 1, ActivityLogFilters(correlation_id="shared"), page_size=1
        )
        assert count == 2 and events[0].id == 1
        samples, count = query_metrics(session, 1, MetricFilters(), page=2, page_size=1)
        assert count == 3 and samples[0].id == 2
        assert query_activity_logs(session, 1, ActivityLogFilters(resource_id=3))[1] == 0
        assert query_metrics(session, 1, MetricFilters(resource_id=3))[1] == 0


@pytest.mark.parametrize(
    ("path", "cases"),
    [
        ("/api/v1/activity-logs", [
            ({"resource_id": 1}, [1, 3]),
            ({"correlation_id": "shared"}, [1, 2]),
            ({"caller": "bob"}, [2, 3]),
            ({"operation": "StopInstances"}, [2]),
            ({"start": "2026-01-01T00:02:00", "end": "2026-01-01T00:02:00"}, [2]),
            ({"start": "2026-01-01T01:02:00+01:00",
              "end": "2026-01-01T01:02:00+01:00"}, [2]),
            ({"resource_id": 2, "caller": "bob", "operation": "StopInstances",
              "correlation_id": "shared", "start": "2026-01-01T00:02:00",
              "end": "2026-01-01T00:02:00"}, [2]),
            ({"cloud": "aws"}, [2]),
        ]),
        ("/api/v1/metrics", [
            ({"resource_id": 1}, [1, 3]),
            ({"metric_name": "CPUUtilization"}, [2]),
            ({"start": "2026-01-01T00:02:00", "end": "2026-01-01T00:02:00"}, [2]),
            ({"start": "2026-01-01T01:02:00+01:00",
              "end": "2026-01-01T01:02:00+01:00"}, [2]),
            ({"resource_id": 2, "metric_name": "CPUUtilization",
              "start": "2026-01-01T00:02:00", "end": "2026-01-01T00:02:00"}, [2]),
            ({"cloud": "aws"}, [2]),
        ]),
    ],
)
def test_filters_and_pagination(telemetry, path, cases):
    client, settings, _ = telemetry
    for params, ids in cases:
        response = client.get(path, params=params, headers=headers(settings))
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == len(ids)
        assert [item["id"] for item in body["items"]] == ids
    pages = [
        client.get(path, params={"page": page, "page_size": 1}, headers=headers(settings)).json()
        for page in (1, 2, 3, 4)
    ]
    assert [page["total"] for page in pages] == [3] * 4
    assert [page["items"][0]["id"] for page in pages[:3]] == [1, 2, 3]
    assert pages[3] == {"items": [], "total": 3, "page": 4, "page_size": 1}


@pytest.mark.parametrize("path", ["/api/v1/activity-logs", "/api/v1/metrics"])
def test_auth_isolation_and_validation(telemetry, path):
    client, settings, _ = telemetry
    assert client.get(path).status_code == 401
    for user in (1, 2, 3):
        assert client.get(path, headers=headers(settings, user)).json()["total"] == 3
        assert client.get(path, params={"resource_id": 3}, headers=headers(settings, user)).json()[
            "total"
        ] == 0
    assert client.get(path, headers=headers(settings, 4)).json()["total"] == 1
    assert client.get(path, params={"resource_id": 1}, headers=headers(settings, 4)).json()[
        "total"
    ] == 0
    for params in ({"page": 0}, {"page_size": 101}, {"cloud": "other"}, {"start": "invalid"}):
        assert client.get(path, params=params, headers=headers(settings)).status_code == 422
