from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth.dev import mint_dev_token
from app.core.config import Settings, get_settings
from app.domain.cost import detect_anomalies, detect_idle_resources
from app.main import create_app
from app.persistence.base import Base
from app.persistence.models import (
    CloudAccount,
    CostRecord,
    MetricSample,
    Provider,
    Resource,
    Role,
    Tenant,
    User,
)
from app.persistence.session import get_session

END = date(2025, 1, 15)


def test_anomaly_detection():
    series = {END - timedelta(days=i): Decimal(10) for i in range(10)}
    assert detect_anomalies(series) == []
    series[END] = Decimal(50)
    assert [item["date"] for item in detect_anomalies(series)] == [END]
    assert detect_anomalies({END: Decimal(100)}) == []
    del series[END - timedelta(days=3)]
    assert detect_anomalies(series) == []
    zero = {END - timedelta(days=i): Decimal(0) for i in range(1, 8)}
    zero[END] = Decimal(1)
    assert len(detect_anomalies(zero)) == 1


def test_idle_detection():
    samples = [
        (resource, datetime.combine(END - timedelta(days=day), time.min, tzinfo=UTC), value)
        for resource, value, count in ((1, 2.0, 7), (2, 20.0, 7), (3, 1.0, 6), (4, 5.0, 7))
        for day in range(count)
    ]
    assert detect_idle_resources(samples, END) == [
        {"resource_id": 1, "average_cpu_percent": 2.0, "days": 7}
    ]
    assert detect_idle_resources([], END) == []


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(Tenant(id=i, name=f"tenant-{i}") for i in (1, 2))
        session.add_all(User(id=i, tenant_id=i, role=Role.viewer) for i in (1, 2))
        session.add_all(
            CloudAccount(id=i, tenant_id=i, provider=Provider.azure) for i in (1, 2)
        )
        session.add_all(
            Resource(
                id=i, tenant_id=i, cloud_account_id=i, provider=Provider.azure,
                resource_type="vm", region="test", state="running", tags={},
            )
            for i in (1, 2)
        )
        for tenant in (1, 2):
            for day in range(15):
                session.add(CostRecord(
                    tenant_id=tenant, resource_id=tenant, cloud_account_id=tenant,
                    provider=Provider.azure, date=END - timedelta(days=day),
                    amount=Decimal("100" if day == 0 else str(tenant * 10)),
                    currency="USD", is_simulated=True,
                ))
            for day in range(7):
                session.add(MetricSample(
                    tenant_id=tenant, resource_id=tenant, metric_name="cpu_percent",
                    timestamp=datetime.combine(END - timedelta(days=day), time.min, tzinfo=UTC),
                    value=float(tenant),
                ))
        session.add_all([
            CostRecord(tenant_id=1, cloud_account_id=1, provider=Provider.azure,
                       date=END, amount=Decimal(5), currency="EUR", is_simulated=True),
            CostRecord(tenant_id=1, cloud_account_id=1, provider=Provider.azure,
                       date=END, amount=Decimal(9999), currency="USD", is_simulated=False),
            CostRecord(tenant_id=1, resource_id=2, cloud_account_id=1, provider=Provider.azure,
                       date=END, amount=Decimal(9999), currency="USD", is_simulated=True),
            CostRecord(tenant_id=1, cloud_account_id=2, provider=Provider.azure,
                       date=END, amount=Decimal(9999), currency="USD", is_simulated=True),
            CostRecord(tenant_id=1, cloud_account_id=1, resource_group_id=2, provider=Provider.azure,
                       date=END, amount=Decimal(9999), currency="USD", is_simulated=True),
        ])
        for day in range(7):
            session.add(MetricSample(
                tenant_id=1, resource_id=2, metric_name="cpu_percent",
                timestamp=datetime.combine(END - timedelta(days=day), time.min, tzinfo=UTC),
                value=0,
            ))
        session.commit()
    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as test_client:
        yield test_client, settings
    engine.dispose()


def test_endpoints_are_scoped_and_labeled(client):
    test_client, settings = client
    for endpoint in ("overview", "by-provider", "by-group", "trends", "anomalies",
                     "idle-resources", "recommendations"):
        url = f"/api/v1/cost/{endpoint}"
        assert test_client.get(url).status_code == 401
        param = {"month": str(END)} if endpoint in ("overview", "by-provider", "by-group") else {
            "end_date": str(END)
        }
        for tenant in (1, 2):
            token = mint_dev_token(tenant, settings=settings)
            response = test_client.get(url, params=param, headers={"Authorization": "Bearer " + token})
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["simulated"] is True
            assert body["label"] == "Simulated/estimated data, not actual billing"
            items = body.get("items", body.get("totals"))
            if endpoint == "overview":
                totals = {item["currency"]: Decimal(item["amount"]) for item in items}
                assert totals["USD"] == 100 + tenant * 10 * 14
                assert ("EUR" in totals) == (tenant == 1)
            if endpoint == "by-provider":
                assert {item["currency"] for item in items} == ({"EUR", "USD"} if tenant == 1 else {"USD"})
                assert next(Decimal(item["amount"]) for item in items if item["currency"] == "USD") == (
                    100 + tenant * 10 * 14
                )
            if endpoint == "by-group":
                assert {item["cloud_account_id"] for item in items} == {tenant}
                assert all(item["resource_group_id"] is None for item in items)
            if endpoint == "trends":
                assert sum(Decimal(item["amount"]) for item in items if item["currency"] == "USD") == (
                    100 + tenant * 10 * 14
                )
            if endpoint == "anomalies":
                assert [(item["date"], item["currency"]) for item in items] == [(str(END), "USD")]
            if endpoint in ("idle-resources", "recommendations"):
                assert [item["resource_id"] for item in items] == [tenant]
            if endpoint == "recommendations":
                assert Decimal(items[0]["estimated_savings"]["amount"]) == (
                    Decimal(100 + tenant * 10 * 14) * 2
                )
                assert items[0]["evidence"] and items[0]["assumptions"] and items[0]["confidence"]


def test_invalid_date_is_rejected(client):
    test_client, settings = client
    token = mint_dev_token(1, settings=settings)
    for endpoint, parameter in (("overview", "month"), ("trends", "end_date")):
        response = test_client.get(
            f"/api/v1/cost/{endpoint}", params={parameter: "9999-12-31"},
            headers={"Authorization": "Bearer " + token},
        )
        assert response.status_code == 422
