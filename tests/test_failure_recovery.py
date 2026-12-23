import json
from dataclasses import replace
from datetime import timedelta

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from test_investigations_api import create, headers

from app.ai.orchestrator import TOOLS
from app.ai.providers import AIResponse, MockAIProvider, ProviderTimeout, ToolCall
from app.persistence.models import Investigation, InvestigationStep
from app.workflows import investigations as worker

pytest_plugins = ("test_investigations_api",)


def scripted():
    return MockAIProvider([
        AIResponse(tool_calls=[ToolCall("1", "get_resource_details", {"resource_id": 1})]),
        AIResponse(text=json.dumps({
            "observations": [{"text": "Found VM", "evidence_ids": ["resource:1"]}],
        })),
    ])


def test_provider_timeout_preserves_previous_step(setup, monkeypatch):
    client, settings, _, _ = setup
    provider = scripted()
    complete = provider.complete

    def timeout(messages, tools=None):
        if provider.received_calls:
            raise ProviderTimeout()
        return complete(messages, tools)

    monkeypatch.setattr(provider, "complete", timeout)
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: provider)
    item = create(client, settings).json()
    worker.run_investigation_task(item["id"])
    detail = client.get(f"/api/investigations/{item['id']}", headers=headers(settings)).json()
    assert detail["status"] == "timed_out"
    assert detail["steps"][0]["cited_evidence_ids"] == ["resource:1"]


def test_cloud_throttling_retries_then_notes_missing_evidence(setup, monkeypatch):
    from azure.core.exceptions import HttpResponseError

    client, settings, _, _ = setup
    attempts = []
    delays = []

    def throttled(context, args):
        attempts.append(1)
        error = HttpResponseError("throttled")
        error.status_code = 429
        raise error

    tool = TOOLS["get_resource_details"]
    monkeypatch.setitem(TOOLS, tool.name, replace(tool, handler=throttled))
    monkeypatch.setattr("app.ai.orchestrator.time.sleep", delays.append)
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: scripted())
    item = create(client, settings).json()
    worker.run_investigation_task(item["id"])
    detail = client.get(f"/api/investigations/{item['id']}", headers=headers(settings)).json()
    assert len(attempts) == 3 and delays == [1, 2]
    assert detail["status"] == "completed"
    assert any("get_resource_details" in x for x in detail["result"]["missing_evidence"])


def test_partial_tool_failure_is_reported_even_if_provider_omits_it(setup, monkeypatch):
    client, settings, _, _ = setup

    def fail(context, args):
        raise RuntimeError("private details")

    tool = TOOLS["query_activity_logs"]
    monkeypatch.setitem(TOOLS, tool.name, replace(tool, handler=fail))
    provider = MockAIProvider([
        AIResponse(tool_calls=[
            ToolCall("1", "query_activity_logs", {"resource_id": 1}),
            ToolCall("2", "get_resource_details", {"resource_id": 1}),
        ]),
        AIResponse(text=json.dumps({
            "observations": [{"text": "Found VM", "evidence_ids": ["resource:1"]}],
        })),
    ])
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: provider)
    item = create(client, settings).json()
    worker.run_investigation_task(item["id"])
    detail = client.get(f"/api/investigations/{item['id']}", headers=headers(settings)).json()
    assert detail["status"] == "completed"
    assert any("query_activity_logs" in x for x in detail["result"]["missing_evidence"])
    assert detail["result"]["observations"][0]["evidence_ids"] == ["resource:1"]
    assert "private details" not in json.dumps(detail)


def test_worker_soft_timeout_during_tool_execution(setup, monkeypatch):
    client, settings, _, _ = setup

    def timeout(context, args):
        raise SoftTimeLimitExceeded()

    tool = TOOLS["get_resource_details"]
    monkeypatch.setitem(TOOLS, tool.name, replace(tool, handler=timeout))
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: scripted())
    item = create(client, settings).json()
    worker.run_investigation_task(item["id"])
    detail = client.get(f"/api/investigations/{item['id']}", headers=headers(settings)).json()
    assert detail["status"] == "timed_out" and detail["error"]


def test_database_interruption_retries_step_commit(setup, monkeypatch):
    client, settings, factory, _ = setup
    original = factory.class_.commit
    failed = []

    def commit(session):
        if any(isinstance(obj, InvestigationStep) for obj in session.new) and not failed:
            failed.append(True)
            raise OperationalError("commit", {}, Exception("connection lost"),
                                   connection_invalidated=True)
        return original(session)

    monkeypatch.setattr(factory.class_, "commit", commit)
    monkeypatch.setattr("app.workflows.investigations.time.sleep", lambda _: None)
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: scripted())
    item = create(client, settings).json()
    worker.run_investigation_task(item["id"])
    detail = client.get(f"/api/investigations/{item['id']}", headers=headers(settings)).json()
    assert failed and detail["status"] == "completed"
    assert len(detail["steps"]) == 1
    assert detail["steps"][0]["cited_evidence_ids"] == ["resource:1"]


def test_worker_crash_reconciliation_preserves_evidence_and_blocks_redelivery(setup, monkeypatch):
    client, settings, factory, _ = setup
    provider = scripted()
    complete = provider.complete

    def crash(messages, tools=None):
        if provider.received_calls:
            raise SystemExit("simulated worker crash")
        return complete(messages, tools)

    monkeypatch.setattr(provider, "complete", crash)
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: provider)
    item = create(client, settings).json()
    try:
        worker.run_investigation_task(item["id"])
    except SystemExit:
        pass
    with factory() as session:
        assert session.scalar(select(InvestigationStep)).cited_evidence_ids == ["resource:1"]
        session.execute(update(Investigation).where(Investigation.id == item["id"]).values(
            heartbeat_at=worker.now() - timedelta(hours=1)))
        session.commit()
    worker.reconcile_stale_investigations()
    worker.run_investigation_task(item["id"])
    detail = client.get(f"/api/investigations/{item['id']}", headers=headers(settings)).json()
    assert detail["status"] == "interrupted" and detail["error"]
    assert len(detail["steps"]) == 1
    assert detail["steps"][0]["cited_evidence_ids"] == ["resource:1"]


def test_fresh_run_is_not_reconciled_and_running_redelivery_does_not_execute(
    setup, monkeypatch
):
    client, settings, factory, _ = setup
    item = create(client, settings).json()
    with factory() as session:
        session.execute(update(Investigation).where(Investigation.id == item["id"]).values(
            status="running", heartbeat_at=worker.now()))
        session.commit()
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: pytest.fail("executed twice"))
    worker.reconcile_stale_investigations()
    worker.run_investigation_task(item["id"])
    with factory() as session:
        assert session.get(Investigation, item["id"]).status == "running"


def test_reconciliation_fences_inflight_step(setup, monkeypatch):
    client, settings, factory, _ = setup
    tool = TOOLS["get_resource_details"]

    def interrupt(context, args):
        with factory() as session:
            session.execute(update(Investigation).values(
                heartbeat_at=worker.now() - timedelta(hours=1)))
            session.commit()
        worker.reconcile_stale_investigations()
        return {"id": 1}

    monkeypatch.setitem(TOOLS, tool.name, replace(tool, handler=interrupt))
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: scripted())
    item = create(client, settings).json()
    worker.run_investigation_task(item["id"])
    detail = client.get(f"/api/investigations/{item['id']}", headers=headers(settings)).json()
    assert detail["status"] == "interrupted" and detail["steps"] == []


def test_retry_after_ambiguous_step_commit_is_idempotent(setup, monkeypatch):
    client, settings, factory, _ = setup
    original = factory.class_.commit
    failed = []

    def commit(session):
        is_step = any(isinstance(obj, InvestigationStep) for obj in session.new)
        original(session)
        if is_step and not failed:
            failed.append(True)
            raise OperationalError("commit", {}, Exception("connection lost"),
                                   connection_invalidated=True)

    monkeypatch.setattr(factory.class_, "commit", commit)
    monkeypatch.setattr(worker.time, "sleep", lambda _: None)
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: scripted())
    item = create(client, settings).json()
    worker.run_investigation_task(item["id"])
    detail = client.get(f"/api/investigations/{item['id']}", headers=headers(settings)).json()
    assert failed and detail["status"] == "completed" and len(detail["steps"]) == 1
