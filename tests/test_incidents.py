from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth.dev import mint_dev_token
from app.core.config import Settings, get_settings
from app.main import create_app
from app.persistence.base import Base
from app.persistence.models import (
    ActivityEvent,
    CloudAccount,
    EvidenceItem,
    Incident,
    IncidentEvent,
    IncidentResource,
    InvestigationNote,
    MetricSample,
    Provider,
    Resource,
    Role,
    Tenant,
    User,
)
from app.persistence.session import get_session

WHEN = datetime(2025, 1, 1, 4, 30, tzinfo=UTC)
URL = "/api/v1/incidents"


@pytest.fixture
def api():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Tenant(id=1, name="one"), Tenant(id=2, name="two")])
        session.add_all([
            User(id=1, tenant_id=1, role=Role.viewer),
            User(id=2, tenant_id=1, role=Role.operator),
            User(id=3, tenant_id=1, role=Role.admin),
            User(id=4, tenant_id=2, role=Role.operator),
        ])
        for tenant_id in (1, 2):
            session.add(CloudAccount(id=tenant_id, tenant_id=tenant_id, provider=Provider.azure))
            session.add(Resource(
                id=tenant_id, tenant_id=tenant_id, cloud_account_id=tenant_id,
                provider=Provider.azure, resource_type="vm", region="test", state="deallocated",
                tags={},
            ))
        session.add_all([
            Incident(id=1, tenant_id=1, severity="high", status="open", detected_at=WHEN,
                     summary="first", is_synthetic=True),
            Incident(id=2, tenant_id=1, severity="low", status="closed",
                     detected_at=WHEN + timedelta(hours=1), summary="second"),
            Incident(id=3, tenant_id=2, severity="high", status="open", detected_at=WHEN,
                     summary="foreign"),
        ])
        session.add_all([
            IncidentResource(tenant_id=1, incident_id=1, resource_id=1),
            IncidentResource(tenant_id=2, incident_id=3, resource_id=2),
            ActivityEvent(id=1, tenant_id=1, resource_id=1, correlation_id="run",
                          caller="operator", operation="Microsoft.Compute/virtualMachines/deallocate/action",
                          timestamp=WHEN, payload={"status": "succeeded"}),
            MetricSample(id=1, tenant_id=1, resource_id=1, metric_name="cpu",
                         timestamp=WHEN - timedelta(minutes=1), value=5),
        ])
        session.commit()
    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def override_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client, settings, engine
    engine.dispose()


def auth(settings, user=2):
    return {"Authorization": "Bearer " + mint_dev_token(user, settings=settings)}


def test_list_filters_sort_and_pagination(api):
    client, settings, _ = api
    headers = auth(settings, 1)
    for params, expected in [
        ({}, [2, 1]), ({"severity": "high"}, [1]), ({"status": "closed"}, [2]),
        ({"resource_id": 1}, [1]), ({"resource_id": 2}, []),
        ({"start": WHEN.isoformat(), "end": WHEN.isoformat()}, [1]),
        ({"sort": "id", "page_size": 1, "page": 2}, [2]),
        ({"severity": "high", "status": "closed"}, []),
    ]:
        response = client.get(URL, params=params, headers=headers)
        assert response.status_code == 200, response.text
        assert [row["id"] for row in response.json()["items"]] == expected
    assert client.get(URL, params={"page_size": 1}, headers=headers).json()["total"] == 2
    assert client.get(URL, headers=headers).json()["items"][1]["synthetic"] is True
    assert client.get(URL, headers=auth(settings, 4)).json()["total"] == 1


def test_create_note_and_status(api):
    client, settings, _ = api
    for user in (2, 3):
        response = client.post(URL, headers=auth(settings, user), json={
            "severity": "medium", "status": "open", "detected_at": WHEN.isoformat(),
            "summary": "new incident", "resource_ids": [1], "synthetic": True,
        })
        assert response.status_code == 201, response.text
        incident_id = response.json()["id"]
        assert response.json()["synthetic"] is True
        note = client.post(f"{URL}/{incident_id}/notes", headers=auth(settings, user),
                           json={"text": "investigating"})
        assert note.status_code == 201
        assert note.json()["author"] == str(user)
        response = client.patch(f"{URL}/{incident_id}/status", headers=auth(settings, user),
                                json={"status": "resolved"})
        assert response.status_code == 200
        assert response.json()["status"] == "resolved"
        detail = client.get(f"{URL}/{incident_id}", headers=auth(settings, 1)).json()
        assert detail["resource_ids"] == [1]
        assert detail["notes"][0]["text"] == "investigating"


def test_investigation_persists_detail_and_keeps_hypothesis_separate(api):
    client, settings, engine = api
    response = client.post(f"{URL}/1/investigate", headers=auth(settings),
                           json={"resource_id": 1, "when": WHEN.isoformat()})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["synthetic"] is True
    assert result["confidence"] == "medium"
    assert "may have" in result["hypothesis"]
    assert [(entry["kind"], entry["source_id"]) for entry in result["timeline"]] == [
        ("metric", 1), ("observation", 1),
    ]
    detail = client.get(f"{URL}/1", headers=auth(settings, 1)).json()
    assert detail["root_cause_hypothesis"] == result["hypothesis"]
    assert detail["hypothesis_confidence"] == result["confidence"]
    assert detail["related_events"][0]["id"] == 1
    assert len(detail["evidence"]) == 2
    assert detail["timeline"] == result["timeline"]
    assert detail["recommended_remediation"]
    assert detail["notes"][0]["author"] == "investigation-engine"
    with Session(engine) as session:
        assert session.get(Incident, 1).root_cause_hypothesis == result["hypothesis"]
        assert session.query(EvidenceItem).count() == 2
        assert session.query(IncidentEvent).count() == 1


def test_rbac_and_tenant_isolation(api):
    client, settings, _ = api
    create = {"severity": "high", "status": "open", "detected_at": WHEN.isoformat(),
              "summary": "test", "resource_ids": [1]}
    requests = [
        ("post", URL, create),
        ("post", f"{URL}/1/notes", {"text": "note"}),
        ("patch", f"{URL}/1/status", {"status": "closed"}),
        ("post", f"{URL}/1/investigate", {"resource_id": 1, "when": WHEN.isoformat()}),
    ]
    for method, url, body in requests:
        assert getattr(client, method)(url, headers=auth(settings, 1), json=body).status_code == 403
        assert getattr(client, method)(url, json=body).status_code == 401
    for incident_id in (3, 999):
        assert client.get(f"{URL}/{incident_id}", headers=auth(settings)).status_code == 404
        for method, suffix, body in [
            ("post", "notes", {"text": "x"}), ("patch", "status", {"status": "x"}),
            ("post", "investigate", {"resource_id": 1, "when": WHEN.isoformat()}),
        ]:
            assert getattr(client, method)(
                f"{URL}/{incident_id}/{suffix}", headers=auth(settings), json=body
            ).status_code == 404
    assert client.post(URL, headers=auth(settings), json={**create, "resource_ids": [2]}).status_code == 404
    assert client.post(f"{URL}/1/investigate", headers=auth(settings),
                       json={"resource_id": 2, "when": WHEN.isoformat()}).status_code == 404
    assert client.get(f"{URL}/3", headers=auth(settings, 4)).json()["status"] == "open"


def test_detail_filters_cross_tenant_links(api):
    client, settings, engine = api
    with Session(engine) as session:
        session.add_all([
            IncidentResource(tenant_id=1, incident_id=1, resource_id=2),
            InvestigationNote(tenant_id=2, incident_id=1, author="other", timestamp=WHEN, text="hidden"),
            ActivityEvent(id=2, tenant_id=2, resource_id=2, correlation_id="", caller="other",
                          operation="hidden", timestamp=WHEN, payload={}),
            IncidentEvent(tenant_id=1, incident_id=1, event_id=2),
            EvidenceItem(tenant_id=1, incident_id=1, kind="observation", activity_event_id=2,
                         description="hidden"),
        ])
        session.commit()
    detail = client.get(f"{URL}/1", headers=auth(settings, 1)).json()
    assert detail["resource_ids"] == [1]
    assert detail["notes"] == detail["related_events"] == detail["evidence"] == detail["timeline"] == []
    assert client.get(URL, params={"resource_id": 2}, headers=auth(settings, 1)).json()["total"] == 0


@pytest.mark.parametrize("params", [
    {"sort": "bad"}, {"page": 0}, {"page_size": 101}, {"resource_id": 0},
    {"start": "2025-01-02T00:00:00Z", "end": "2025-01-01T00:00:00Z"}, {"start": "bad"},
])
def test_invalid_list_input(api, params):
    client, settings, _ = api
    assert client.get(URL, params=params, headers=auth(settings)).status_code == 422


def test_invalid_write_input(api):
    client, settings, _ = api
    for method, url, body in [
        ("post", URL, {"severity": "", "status": "open", "summary": "x", "detected_at": "bad"}),
        ("post", f"{URL}/1/notes", {"text": "   "}),
        ("patch", f"{URL}/1/status", {"status": ""}),
        ("post", f"{URL}/1/investigate", {"resource_id": -1, "when": "bad"}),
        ("post", f"{URL}/1/notes", {"text": "x", "author": "impersonated"}),
    ]:
        assert getattr(client, method)(url, headers=auth(settings), json=body).status_code == 422
