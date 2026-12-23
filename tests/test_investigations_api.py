import json

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.ai.providers import AIResponse, MockAIProvider, ToolCall
from app.auth.dev import mint_dev_token
from app.core.config import Settings, get_settings
from app.main import create_app
from app.persistence import session as session_module
from app.persistence.base import Base
from app.persistence.models import (
    CloudAccount,
    Incident,
    Investigation,
    InvestigationStep,
    Provider,
    Resource,
    Role,
    Tenant,
    User,
)
from app.persistence.session import get_session
from app.workflows import investigations as worker


@pytest.fixture
def setup(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        session.add_all([
            Tenant(id=1, name="first"), Tenant(id=2, name="second"),
            User(id=1, tenant_id=1, role=Role.operator),
            User(id=2, tenant_id=1, role=Role.viewer),
            User(id=3, tenant_id=2, role=Role.admin),
            CloudAccount(id=1, tenant_id=1, provider=Provider.azure),
            Resource(id=1, tenant_id=1, cloud_account_id=1, provider=Provider.azure,
                     resource_type="vm", region="test", state="running", tags={}),
        ])
        session.commit()
    monkeypatch.setattr(session_module, "SessionLocal", factory)
    queued = []
    monkeypatch.setattr(worker.run_investigation_task, "delay", queued.append)
    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client, settings, factory, queued
    engine.dispose()


def headers(settings, user=1):
    token = mint_dev_token(user, settings=settings)
    return {"Authorization": "Bearer " + token}


def create(client, settings, **body):
    return client.post("/api/investigations", headers=headers(settings),
                       json={"question": "Investigate the VM", **body})


def test_start_list_detail_roles_and_tenant_isolation(setup):
    client, settings, factory, queued = setup
    assert client.post("/api/investigations", json={"question": "q"}).status_code == 401
    assert client.post("/api/investigations", headers=headers(settings, 2),
                       json={"question": "q"}).status_code == 403
    assert create(client, settings, question=" ").status_code == 422
    assert create(client, settings, incident_id=100).status_code == 404
    response = create(client, settings)
    assert response.status_code == 202
    item = response.json()
    assert (item["status"], item["provider"], item["is_mock"]) == ("queued", "mock", True)
    assert queued == [item["id"]]
    path = f"/api/investigations/{item['id']}"
    assert client.get(path, headers=headers(settings, 2)).json()["steps"] == []
    assert len(client.get("/api/investigations", headers=headers(settings, 2)).json()) == 1
    assert client.get("/api/investigations", headers=headers(settings, 3)).json() == []
    assert client.get(path, headers=headers(settings, 3)).status_code == 404
    assert client.post(path + "/cancel", headers=headers(settings, 3)).status_code == 404
    assert client.post(path + "/cancel", headers=headers(settings, 2)).status_code == 403
    with factory() as session:
        assert session.get(Investigation, item["id"]).created_by == 1


def test_steps_are_committed_and_final_result_recorded(setup, monkeypatch):
    client, settings, factory, _ = setup
    provider = MockAIProvider([
        AIResponse(tool_calls=[ToolCall("1", "get_resource_details", {"resource_id": 1})]),
        AIResponse(text=json.dumps({"observations": [
            {"text": "Found VM", "evidence_ids": ["resource:1"]},
        ]})),
    ])
    original = provider.complete

    def complete(messages, tools=None):
        if len(provider.received_calls) == 1:
            with factory() as session:
                step = session.scalar(select(InvestigationStep))
                assert step.tool_name == "get_resource_details"
                assert step.cited_evidence_ids == ["resource:1"]
        return original(messages, tools)

    monkeypatch.setattr(provider, "complete", complete)
    monkeypatch.setattr(worker, "get_ai_provider", lambda settings: provider)
    item = create(client, settings).json()
    worker.run_investigation_task(item["id"])
    worker.run_investigation_task(item["id"])
    detail = client.get(f"/api/investigations/{item['id']}", headers=headers(settings)).json()
    assert detail["status"] == "completed"
    assert detail["progress"] == 1
    assert detail["result"]["observations"][0]["evidence_ids"] == ["resource:1"]
    assert len(detail["steps"]) == 1 and detail["steps"][0]["sequence"] == 1
    assert detail["started_at"] and detail["finished_at"] and detail["heartbeat_at"]


def test_cancel_queued_and_running_stops_work(setup, monkeypatch):
    client, settings, factory, _ = setup
    first = create(client, settings).json()["id"]
    path = f"/api/investigations/{first}"
    cancelled = client.post(path + "/cancel", headers=headers(settings)).json()
    assert cancelled["status"] == "cancelled" and cancelled["finished_at"]
    worker.run_investigation_task(first)
    assert client.get(path, headers=headers(settings)).json()["started_at"] is None

    second = create(client, settings).json()["id"]
    path = f"/api/investigations/{second}"
    provider = MockAIProvider([
        AIResponse(tool_calls=[ToolCall("1", "get_resource_details", {"resource_id": 1})]),
        AIResponse(tool_calls=[ToolCall("2", "get_resource_details", {"resource_id": 1})]),
    ])
    original = provider.complete

    def complete(messages, tools=None):
        if len(provider.received_calls) == 1:
            with factory() as session:
                assert session.scalar(select(InvestigationStep)).sequence == 1
            assert client.post(path + "/cancel", headers=headers(settings)).json()["cancel_requested"]
        return original(messages, tools)

    monkeypatch.setattr(provider, "complete", complete)
    monkeypatch.setattr(worker, "get_ai_provider", lambda settings: provider)
    worker.run_investigation_task(second)
    result = client.get(path, headers=headers(settings)).json()
    assert result["status"] == "cancelled"
    assert len(result["steps"]) == 1
    assert result["result"]["status"] == "cancelled"


def test_incident_is_tenant_scoped_and_enqueue_failure(setup, monkeypatch):
    from datetime import UTC, datetime

    client, settings, factory, _ = setup
    with factory() as session:
        session.add(Incident(id=1, tenant_id=2, severity="high", status="open",
                             detected_at=datetime.now(UTC), summary="incident"))
        session.commit()
    assert create(client, settings, incident_id=1).status_code == 404

    def fail(_):
        raise ConnectionError()

    monkeypatch.setattr(worker.run_investigation_task, "delay", fail)
    assert create(client, settings).status_code == 503
    with factory() as session:
        run = session.scalar(select(Investigation))
        assert run.status == "failed" and run.finished_at is not None


def test_eager_execution_and_worker_errors(setup, monkeypatch):
    client, settings, _, _ = setup
    task = worker.run_investigation_task
    monkeypatch.setattr(task, "delay", lambda *args: task.apply(args=args, throw=True))
    monkeypatch.setattr(worker, "get_ai_provider", lambda settings: MockAIProvider([
        AIResponse(text='{"missing_evidence": ["No evidence"]}'),
    ]))
    item = create(client, settings).json()
    assert item["status"] == "completed" and item["is_mock"] is True
    assert "No evidence" in item["result"]["missing_evidence"]

    def timeout(settings):
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr(worker, "get_ai_provider", timeout)
    item = create(client, settings).json()
    assert item["status"] == "timed_out"
    assert item["finished_at"] and item["error"]

    def fail(settings):
        raise RuntimeError("sensitive provider details")

    monkeypatch.setattr(worker, "get_ai_provider", fail)
    item = create(client, settings).json()
    assert item["status"] == "failed"
    assert item["error"] == "Investigation failed."
