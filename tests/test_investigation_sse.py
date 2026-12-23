import asyncio
import json
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.investigations import investigation_events, tenant_events
from app.auth.dependencies import Principal
from app.auth.dev import mint_dev_token
from app.core.config import Settings, get_settings
from app.main import create_app
from app.persistence.base import Base
from app.persistence.models import Investigation, InvestigationStep, Role, Tenant, User
from app.persistence.session import get_session


@pytest.fixture
def setup(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'events.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        session.add_all([
            Tenant(id=1, name="one"), Tenant(id=2, name="two"),
            User(id=1, tenant_id=1, role=Role.viewer),
            User(id=2, tenant_id=2, role=Role.viewer),
            Investigation(id=1, tenant_id=1, created_by=1, question="private",
                          status="completed", progress=2, provider="mock",
                          result={"secret": "private result"}, error="private error"),
            Investigation(id=2, tenant_id=2, created_by=2, question="other tenant",
                          status="failed", progress=0, provider="mock"),
        ])
        session.commit()
    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret",
                        investigation_sse_poll_interval=0.001)
    app = create_app()

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    with factory() as session:
        session.add_all([
            InvestigationStep(investigation_id=1, tenant_id=1, sequence=sequence,
                              kind="tool", tool_name="get_resource_details",
                              arguments={"secret": "private argument"},
                              result_summary="private summary", cited_evidence_ids=[])
            for sequence in (2, 1)
        ])
        session.commit()
    with TestClient(app) as client:
        yield client, settings, factory, engine
    engine.dispose()


def headers(settings, user=1):
    token = mint_dev_token(user, settings=settings)
    return {"Authorization": "Bearer " + token}


def parse(text):
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in fields:
            events.append((fields["event"], fields.get("id"), json.loads(fields["data"])))
    return events


def test_order_terminal_resume_and_safe_payload(setup):
    client, settings, _, _ = setup
    url = "/api/investigations/1/events"
    response = client.get(url, headers=headers(settings))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse(response.text)
    assert [event[0] for event in events] == ["status", "step", "step", "terminal"]
    assert [event[1] for event in events[1:3]] == ["1", "2"]
    assert events[-1][2]["status"] == "completed"
    assert "private" not in response.text
    response = client.get(url, headers={**headers(settings), "Last-Event-ID": "1"})
    assert [(event[0], event[1]) for event in parse(response.text)] == [
        ("status", None), ("step", "2"), ("terminal", None),
    ]
    assert client.get(url, headers={**headers(settings), "Last-Event-ID": "-1"}).status_code == 400


def test_authentication_and_tenant_isolation(setup):
    client, settings, _, _ = setup
    url = "/api/investigations/1/events"
    assert client.get(url).status_code == 401
    assert client.get("/api/investigations/events").status_code == 401
    assert client.get(url, headers=headers(settings, 2)).status_code == 404
    token = mint_dev_token(1, settings=settings)
    assert client.get(url, params={"token": token}).status_code == 200
    assert client.get("/api/investigations", params={"token": token}).status_code == 401
    assert client.get(url, params={"token": "invalid"}).status_code == 401


class Connection:
    disconnected = False

    async def is_disconnected(self):
        return self.disconnected


def test_live_updates_tenant_stream_and_disconnect(setup):
    _, _, factory, engine = setup
    principal = Principal(user_id=1, tenant_id=1, role=Role.viewer)

    async def exercise():
        connection = Connection()
        tenant = tenant_events(connection, engine, principal, 0.001)
        initial = parse(await anext(tenant))
        assert initial[0][2]["investigation_id"] == 1
        assert await anext(tenant) == ": heartbeat\n\n"
        with factory() as session:
            item = session.get(Investigation, 1)
            item.status = "running"
            item.progress = 3
            session.commit()
        changed = parse(await anext(tenant))
        assert changed[0][2] == {"investigation_id": 1, "status": "running", "progress": 3}
        assert await anext(tenant) == ": heartbeat\n\n"
        connection.disconnected = True
        with pytest.raises(StopAsyncIteration):
            await anext(tenant)

        connection = Connection()
        stream = investigation_events(connection, engine, principal, 1, 2, 0.001)
        assert parse(await anext(stream))[0][2]["status"] == "running"
        assert await anext(stream) == ": heartbeat\n\n"
        with factory() as session:
            item = session.get(Investigation, 1)
            item.status = "failed"
            session.add(InvestigationStep(
                investigation_id=1, tenant_id=1, sequence=3, kind="tool", tool_name="lookup",
                arguments={}, result_summary="", cited_evidence_ids=[],
            ))
            session.commit()
        assert parse(await anext(stream))[0][2]["status"] == "failed"
        assert parse(await anext(stream))[0][1] == "3"
        assert parse(await anext(stream))[0][0] == "terminal"
        with pytest.raises(StopAsyncIteration):
            await anext(stream)

    asyncio.run(exercise())


def test_tenant_endpoint_over_http(setup):
    client, settings, factory, _ = setup
    server = uvicorn.Server(uvicorn.Config(client.app, log_level="error", lifespan="off"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.01)
            assert server.started
            url = f"http://127.0.0.1:{sock.getsockname()[1]}/api/investigations/events"
            token = mint_dev_token(1, settings=settings)
            with httpx.stream("GET", url, params={"token": token}, timeout=5) as response:
                assert response.status_code == 200
                lines = response.iter_lines()
                assert next(lines) == "event: status"
                assert json.loads(next(lines)[6:])["investigation_id"] == 1
                assert next(lines) == ""
                assert next(lines) == ": heartbeat"
                assert next(lines) == ""
                with factory() as session:
                    session.get(Investigation, 1).status = "failed"
                    session.commit()
                while True:
                    if next(lines) == "event: status":
                        assert json.loads(next(lines)[6:])["status"] == "failed"
                        break
        finally:
            server.should_exit = True
            thread.join(timeout=5)
        assert not thread.is_alive()
