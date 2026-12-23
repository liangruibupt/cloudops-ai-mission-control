from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.api.dashboard as dashboard_api
from app.auth.dev import mint_dev_token
from app.core.config import Settings, get_settings
from app.main import create_app
from app.persistence.base import Base
from app.persistence.models import (
    CloudAccount,
    CostRecord,
    Incident,
    IncidentResource,
    MetricSample,
    Resource,
    Role,
    Tenant,
    User,
)
from app.persistence.session import get_session


@pytest.fixture
def dashboard(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(dashboard_api, "datetime", FixedDateTime)
    with Session(engine) as session:
        session.add_all([Tenant(id=1, name="one"), Tenant(id=2, name="two")])
        session.add_all(User(id=i, tenant_id=i, role=Role.viewer) for i in (1, 2))
        session.add_all([
            CloudAccount(id=1, tenant_id=1, provider="azure"),
            CloudAccount(id=2, tenant_id=1, provider="aws"),
            CloudAccount(id=3, tenant_id=2, provider="aws"),
        ])
        for id, tenant, account, provider, kind, region, state in [
            (1, 1, 1, "azure", "vm", "east", "running"),
            (2, 1, 1, "azure", "vm", "east", "deallocated"),
            (3, 1, 2, "aws", "ec2", "west", "stopped"),
            (4, 1, 2, "aws", "disk", "west", "running"),
            (5, 2, 3, "aws", "ec2", "west", "running"),
        ]:
            session.add(Resource(
                id=id, tenant_id=tenant, cloud_account_id=account, provider=provider,
                resource_type=kind, region=region, state=state, tags={}, last_synced_at=None,
            ))
        for id, tenant, severity, status in [
            (1, 1, "critical", "open"), (2, 1, "high", "investigating"),
            (3, 1, "critical", "resolved"), (4, 1, "critical", "open"),
            (5, 2, "critical", "open"),
        ]:
            session.add(Incident(
                id=id, tenant_id=tenant, severity=severity, status=status,
                detected_at=now, summary="test",
            ))
        session.add_all([
            IncidentResource(tenant_id=1, incident_id=1, resource_id=1),
            IncidentResource(tenant_id=1, incident_id=1, resource_id=2),
            IncidentResource(tenant_id=1, incident_id=2, resource_id=3),
            IncidentResource(tenant_id=2, incident_id=5, resource_id=5),
            # Deliberately inconsistent links test tenant checks on both sides.
            IncidentResource(tenant_id=2, incident_id=4, resource_id=1),
            IncidentResource(tenant_id=1, incident_id=5, resource_id=1),
        ])
        for tenant, resource, account, provider, days, amount, currency, simulated in [
            (1, 1, 1, "azure", 0, "10.00", "USD", True),
            (1, 2, 1, "azure", 29, "5.25", "USD", True),
            (1, 3, 2, "aws", 1, "7.00", "EUR", True),
            (1, None, 2, "aws", 1, "2.00", "USD", True),
            (1, 1, 1, "azure", 30, "100.00", "USD", True),
            (1, 1, 1, "azure", -1, "100.00", "USD", True),
            (1, 1, 1, "azure", 0, "100.00", "USD", False),
            (2, 5, 3, "aws", 0, "900.00", "USD", True),
        ]:
            session.add(CostRecord(
                tenant_id=tenant, resource_id=resource, cloud_account_id=account,
                provider=provider, date=now.date() - timedelta(days=days),
                amount=Decimal(amount), currency=currency, is_simulated=simulated,
            ))
        for tenant, resource, days, value in [
            (1, 1, 0.1, 10), (1, 1, 0.1, 30), (1, 3, 3, 40),
            (1, 1, 15, 50), (1, 1, 60, 60), (1, 1, 95, 70),
            (1, 1, -1, 80), (2, 5, 0.1, 900), (1, 5, 0.1, 1000),
        ]:
            session.add(MetricSample(
                tenant_id=tenant, resource_id=resource, metric_name="cpu_percent",
                timestamp=now - timedelta(days=days), value=value,
            ))
        session.commit()

    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client, settings
    engine.dispose()


def headers(settings, user_id=1):
    return {"Authorization": "Bearer " + mint_dev_token(user_id, settings=settings)}


def test_summary_exact_values_and_isolation(dashboard):
    client, settings = dashboard
    assert client.get("/api/v1/dashboard/summary").status_code == 401
    result = client.get("/api/v1/dashboard/summary", headers=headers(settings)).json()
    assert result == {
        "total_resources": 4,
        "running_vms": 1,
        "stopped_vms": 2,
        "active_incidents": 3,
        "critical_alerts": 2,
        "estimated_monthly_spend": {
            "by_currency": {"USD": "17.25", "EUR": "7.00"}, "simulated": True,
        },
        "distribution_by_provider": {"azure": 2, "aws": 2},
        "health_score": 60,
    }
    other = client.get("/api/v1/dashboard/summary", headers=headers(settings, 2)).json()
    assert (other["total_resources"], other["active_incidents"], other["critical_alerts"]) == (1, 1, 1)
    assert other["estimated_monthly_spend"]["by_currency"] == {"USD": "900.00"}
    filtered_other = client.get(
        "/api/v1/dashboard/summary",
        params={"provider": "aws", "type": "ec2", "region": "west"},
        headers=headers(settings, 2),
    ).json()
    assert (filtered_other["total_resources"], filtered_other["active_incidents"]) == (1, 1)
    assert (filtered_other["critical_alerts"], filtered_other["health_score"]) == (1, 85)
    assert filtered_other["estimated_monthly_spend"]["by_currency"] == {"USD": "900.00"}


def test_summary_filters_and_empty_results(dashboard):
    client, settings = dashboard
    auth = headers(settings)
    result = client.get(
        "/api/v1/dashboard/summary",
        params={"provider": "azure", "type": "vm", "region": "east"},
        headers=auth,
    ).json()
    assert (result["total_resources"], result["running_vms"], result["stopped_vms"]) == (2, 1, 1)
    assert (result["active_incidents"], result["critical_alerts"], result["health_score"]) == (1, 1, 85)
    assert result["estimated_monthly_spend"]["by_currency"] == {"USD": "15.25"}
    assert result["distribution_by_provider"] == {"azure": 2}
    empty = client.get(
        "/api/v1/dashboard/summary", params={"region": "missing"}, headers=auth
    ).json()
    assert empty == {
        "total_resources": 0, "running_vms": 0, "stopped_vms": 0,
        "active_incidents": 0, "critical_alerts": 0,
        "estimated_monthly_spend": {"by_currency": {}, "simulated": True},
        "distribution_by_provider": {}, "health_score": 100,
    }


@pytest.mark.parametrize(("range_value", "values"), [
    ("24h", [20]), ("7d", [20, 40]), ("30d", [20, 40, 50]),
    ("90d", [20, 40, 50, 60]),
])
def test_timeseries_ranges_and_filters(dashboard, range_value, values):
    client, settings = dashboard
    auth = headers(settings)
    response = client.get(
        "/api/v1/dashboard/timeseries", params={"range": range_value}, headers=auth
    )
    assert response.status_code == 200
    body = response.json()
    assert body["range"] == range_value
    assert sorted(point["average"] for point in body["points"]) == sorted(values)
    latest = body["points"][-1]
    assert latest["sample_count"] == 2
    assert latest["metric_name"] == "cpu_percent"
    bucket = datetime.fromisoformat(latest["timestamp"])
    assert bucket.minute == bucket.second == bucket.microsecond == 0
    if range_value != "24h":
        assert bucket.hour == 0
    azure = client.get(
        "/api/v1/dashboard/timeseries",
        params={"range": range_value, "provider": "azure", "type": "vm", "region": "east"},
        headers=auth,
    ).json()
    assert 40 not in [point["average"] for point in azure["points"]]
    other = client.get(
        "/api/v1/dashboard/timeseries",
        params={"range": range_value, "provider": "aws", "type": "ec2", "region": "west"},
        headers=headers(settings, 2),
    ).json()
    assert [point["average"] for point in other["points"]] == [900]


def test_timeseries_window_boundaries_and_auth(dashboard):
    client, settings = dashboard
    assert client.get("/api/v1/dashboard/timeseries").status_code == 401
    now = dashboard_api.datetime.now(UTC)
    with contextmanager(client.app.dependency_overrides[get_session])() as session:
        for offset, value in [
            (timedelta(hours=24), 1),
            (timedelta(hours=24, microseconds=1), 2),
            (timedelta(0), 3),
            (-timedelta(microseconds=1), 4),
        ]:
            session.add(MetricSample(
                tenant_id=1, resource_id=1, metric_name="boundary",
                timestamp=now - offset, value=value,
            ))
        session.commit()
    response = client.get("/api/v1/dashboard/timeseries", headers=headers(settings)).json()
    assert response["range"] == "24h"
    assert [point["average"] for point in response["points"] if point["metric_name"] == "boundary"] == [
        1, 3,
    ]


@pytest.mark.parametrize("endpoint", ["summary", "timeseries"])
@pytest.mark.parametrize("params", [
    {"provider": "bad"}, {"type": ""}, {"region": ""},
])
def test_invalid_filters(dashboard, endpoint, params):
    client, settings = dashboard
    assert client.get(
        f"/api/v1/dashboard/{endpoint}", params=params, headers=headers(settings)
    ).status_code == 422


@pytest.mark.parametrize("value", ["", "1h", "365d", "24H"])
def test_invalid_range(dashboard, value):
    client, settings = dashboard
    assert client.get(
        "/api/v1/dashboard/timeseries", params={"range": value}, headers=headers(settings)
    ).status_code == 422
