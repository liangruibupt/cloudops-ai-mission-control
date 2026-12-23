from datetime import datetime, timedelta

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
    Resource,
    ResourceRelationship,
    Role,
    Tenant,
    User,
)
from app.persistence.session import get_session
from app.simulation import generate


@pytest.fixture
def inventory():
    data = generate(42)
    data["resources"][0]["tags"].update({"team": "platform", "note": "100%_ready"})
    data["resources"][1]["tags"]["team"] = "platform"
    data["resources"][0]["last_synced_at"] = (
        datetime.fromisoformat(data["resources"][0]["last_synced_at"]) + timedelta(days=1)
    ).isoformat()
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(Tenant(**row) for row in data["tenants"])
        session.add_all(CloudAccount(**row) for row in data["cloud_accounts"])
        session.add_all(
            Resource(**{**row, "last_synced_at": datetime.fromisoformat(row["last_synced_at"])})
            for row in data["resources"]
        )
        session.add_all(
            User(id=tenant_id, tenant_id=tenant_id, role=Role.viewer)
            for tenant_id in (1, 2)
        )
        session.add_all(
            [User(id=3, tenant_id=1, role=Role.operator), User(id=4, tenant_id=1, role=Role.admin)]
        )
        session.add_all(ResourceRelationship(**row) for row in data["resource_relationships"])
        session.add(
            ResourceRelationship(
                tenant_id=1, resource_id=1, related_resource_id=101, relationship_type="member"
            )
        )
        session.add(
            ResourceRelationship(
                tenant_id=2, resource_id=1, related_resource_id=3, relationship_type="member"
            )
        )
        activity_time = datetime(2026, 1, 1)
        session.add_all(
            ActivityEvent(
                id=event_id,
                tenant_id=1,
                resource_id=1,
                caller="synthetic-caller",
                operation="update",
                timestamp=activity_time + timedelta(minutes=event_id % 3),
                correlation_id=f"synthetic-correlation-{event_id}",
                payload={"internal": "not returned"},
            )
            for event_id in range(1, 106)
        )
        session.add_all(
            ActivityEvent(
                id=event_id,
                tenant_id=tenant_id,
                resource_id=resource_id,
                caller="synthetic-caller",
                operation="update",
                timestamp=activity_time + timedelta(days=1),
                correlation_id=f"synthetic-correlation-{event_id}",
            )
            for event_id, tenant_id, resource_id in (
                (106, 2, 1), (107, 1, 101), (108, 1, 3), (109, 2, 101)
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
        yield client, settings, data
    engine.dispose()


def headers(settings, user_id=1):
    token = mint_dev_token(user_id, settings=settings)
    return {"Authorization": "Bearer " + token}


def test_list_search_and_filters(inventory):
    client, settings, data = inventory
    auth = headers(settings)
    resources = data["resources"][:100]
    cases = [
        ({"q": "SYNTHETIC-AZURE-1-0"}, [resources[0]]),
        ({"q": "100%_ready"}, [resources[0]]),
        ({"q": "platform"}, resources[:2]),
        ({"q": "42"}, [resources[41], resources[42], resources[92]]),
        ({"q": "1"}, [row for row in resources if "1" in str(row["id"]) or "1" in str(row["tags"])]),
        ({"cloud": "aws"}, [row for row in resources if row["provider"] == "aws"]),
        ({"type": "vm"}, [row for row in resources if row["resource_type"] == "vm"]),
        ({"region": "region-a"}, [row for row in resources if row["region"] == "region-a"]),
        ({"status": "deallocated"}, [resources[0]]),
        ([("tag", "team:platform"), ("tag", "synthetic:true")], resources[:2]),
        ([("tag", "team:platform"), ("tag", "name:synthetic-azure-1-0")], resources[:1]),
        ({"cloud": "aws", "type": "vm"}, []),
        ({"tag": "team:missing"}, []),
    ]
    for params, expected in cases:
        response = client.get("/api/v1/resources", params=params, headers=auth)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] == len(expected)
        assert [item["id"] for item in body["items"]] == [row["id"] for row in expected[:20]]


def test_sorting_and_pagination(inventory):
    client, settings, _ = inventory
    auth = headers(settings)
    for field in ("name", "last_synced_at"):
        for prefix in ("", "-"):
            result = client.get(
                "/api/v1/resources",
                params={"sort": prefix + field, "page_size": 100},
                headers=auth,
            ).json()
            values = [item[field] for item in result["items"]]
            assert values == sorted(values, reverse=bool(prefix))
    first = client.get(
        "/api/v1/resources", params={"page_size": 30}, headers=auth
    ).json()
    last = client.get(
        "/api/v1/resources", params={"page": 4, "page_size": 30}, headers=auth
    ).json()
    beyond = client.get(
        "/api/v1/resources", params={"page": 5, "page_size": 30}, headers=auth
    ).json()
    assert (first["total"], first["page"], first["page_size"], len(first["items"])) == (
        100, 1, 30, 30
    )
    assert [item["id"] for item in last["items"]] == list(range(91, 101))
    assert beyond == {"items": [], "total": 100, "page": 5, "page_size": 30}


def test_large_inventory_search_filter_sort_and_paging(inventory):
    client, settings, data = inventory
    sessions = client.app.dependency_overrides[get_session]()
    session = next(sessions)
    try:
        template = data["resources"][0]
        session.add_all(
            Resource(
                **{
                    **template,
                    "id": 201 + index,
                    "tags": {"name": f"bulk-vm-{index:03}", "team": "bulk"},
                    "last_synced_at": datetime.fromisoformat(template["last_synced_at"]),
                }
            )
            for index in range(125)
        )
        session.commit()
    finally:
        sessions.close()

    auth = headers(settings)
    assert client.get("/api/v1/resources", headers=auth).json()["total"] == 225
    names = []
    for page in (1, 2, 3):
        response = client.get(
            "/api/v1/resources",
            params={
                "q": "bulk-vm",
                "cloud": "azure",
                "type": "vm",
                "tag": "team:bulk",
                "sort": "-name",
                "page": page,
                "page_size": 50,
            },
            headers=auth,
        )
        assert response.status_code == 200
        result = response.json()
        assert result["total"] == 125
        assert result["page"] == page
        assert len(result["items"]) == (25 if page == 3 else 50)
        names.extend(item["name"] for item in result["items"])
    assert names == [f"bulk-vm-{index:03}" for index in reversed(range(125))]


def test_detail_auth_and_tenant_isolation(inventory):
    client, settings, _ = inventory
    assert client.get("/api/v1/resources").status_code == 401
    assert client.get("/api/v1/resources/1").status_code == 401
    for user_id, own_id, other_id in ((1, 1, 101), (2, 101, 1)):
        auth = headers(settings, user_id)
        listing = client.get(
            "/api/v1/resources", params={"page_size": 100}, headers=auth
        ).json()
        assert listing["total"] == 100
        assert {item["id"] for item in listing["items"]} == set(range(own_id, own_id + 100))
        assert client.get(
            "/api/v1/resources", params={"q": f"synthetic-azure-{3 - user_id}-0"}, headers=auth
        ).json()["total"] == 0
        detail = client.get(f"/api/v1/resources/{own_id}", headers=auth)
        assert detail.status_code == 200
        assert detail.json() == listing["items"][0]
        assert set(detail.json()) == {
            "id", "name", "provider", "cloud_account_id", "region", "resource_type",
            "state", "tags", "last_synced_at",
        }
        assert client.get(f"/api/v1/resources/{other_id}", headers=auth).status_code == 404
        assert client.get("/api/v1/resources/9999", headers=auth).status_code == 404


@pytest.mark.parametrize("user_id", [1, 3, 4])
@pytest.mark.parametrize(
    ("resource_id", "types"),
    [(1, {"managed_disk", "vnet", "resource_group", "subscription"}),
     (51, {"ebs", "vpc", "region"})],
)
def test_relationships_are_scoped_and_available_to_all_roles(inventory, user_id, resource_id, types):
    client, settings, data = inventory
    response = client.get(
        f"/api/v1/resources/{resource_id}/relationships", headers=headers(settings, user_id)
    )
    assert response.status_code == 200
    relationships = response.json()
    assert {item["resource"]["resource_type"] for item in relationships} == types
    assert {item["resource"]["id"] for item in relationships} == {
        row["related_resource_id"]
        for row in data["resource_relationships"]
        if row["resource_id"] == resource_id
    }
    assert {item["relationship_type"] for item in relationships} == {"attached", "member"}
    auth = headers(settings, user_id)
    assert client.get("/api/v1/resources/101/relationships", headers=auth).status_code == 404
    assert client.get("/api/v1/resources/9999/relationships", headers=auth).status_code == 404
    assert client.get("/api/v1/resources/2/relationships", headers=auth).json() == []
    assert client.get(f"/api/v1/resources/{resource_id}/relationships").status_code == 401


@pytest.mark.parametrize("user_id", [1, 3, 4])
def test_activity_order_limit_and_schema(inventory, user_id):
    client, settings, _ = inventory
    expected_ids = sorted(range(1, 106), key=lambda event_id: (event_id % 3, event_id), reverse=True)
    for params, count in (({}, 20), ({"limit": 1}, 1), ({"limit": 100}, 100)):
        response = client.get(
            "/api/v1/resources/1/activity", params=params, headers=headers(settings, user_id)
        )
        assert response.status_code == 200
        events = response.json()
        assert [event["id"] for event in events] == expected_ids[:count]
        assert events[0] == {
            "id": 104,
            "caller": "synthetic-caller",
            "operation": "update",
            "timestamp": "2026-01-01T00:02:00",
            "correlation_id": "synthetic-correlation-104",
        }


def test_activity_auth_isolation_and_empty(inventory):
    client, settings, _ = inventory
    assert client.get("/api/v1/resources/1/activity").status_code == 401
    for user_id, own_id, foreign_id, empty_id in ((1, 1, 101, 2), (2, 101, 1, 102)):
        auth = headers(settings, user_id)
        response = client.get(f"/api/v1/resources/{own_id}/activity", headers=auth)
        assert response.status_code == 200
        assert all(event["id"] != 106 and event["id"] != 107 for event in response.json())
        if user_id == 2:
            assert [event["id"] for event in response.json()] == [109]
        for resource_id in (foreign_id, 9999):
            response = client.get(f"/api/v1/resources/{resource_id}/activity", headers=auth)
            assert response.status_code == 404
            assert response.json() == {"detail": "Resource not found"}
        response = client.get(f"/api/v1/resources/{empty_id}/activity", headers=auth)
        assert response.status_code == 200
        assert response.json() == []


@pytest.mark.parametrize("limit", [0, -1, 101, "abc"])
def test_activity_invalid_limit(inventory, limit):
    client, settings, _ = inventory
    response = client.get(
        "/api/v1/resources/1/activity", params={"limit": limit}, headers=headers(settings)
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"page": 0}, {"page": -1}, {"page": "abc"}, {"page": 2147483648},
        {"page_size": 0}, {"page_size": 101}, {"sort": "-"}, {"sort": "unknown"},
        {"cloud": "unknown"}, {"q": ""}, {"type": ""}, {"region": ""}, {"status": ""},
        {"tag": "missing-colon"}, {"tag": ":value"}, {"tag": "key:"},
    ],
)
def test_invalid_parameters(inventory, params):
    client, settings, _ = inventory
    assert client.get("/api/v1/resources", params=params, headers=headers(settings)).status_code == 422
