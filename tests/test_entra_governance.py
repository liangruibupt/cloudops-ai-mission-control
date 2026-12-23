import json
import logging
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, local

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.ai.orchestrator import InvestigationResult
from app.auth.entra import jwks_client, provision_user
from app.auth.permissions import PERMISSIONS
from app.core.audit import record_audit
from app.core.config import Settings, get_settings
from app.core.redaction import redact
from app.main import create_app
from app.persistence import session as session_module
from app.persistence.base import Base
from app.persistence.models import AuditLog, Investigation, Role, Tenant, User
from app.persistence.session import get_session
from app.workflows import investigations as worker


@pytest.fixture
def identity(tmp_path, monkeypatch):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    public.update(kid="fixture", use="sig", alg="RS256")
    jwks_client.cache_clear()
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda _: {"keys": [public]})
    engine = create_engine(f"sqlite:///{tmp_path / 'identity.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        session.add_all([Tenant(id=1, name="first"), Tenant(id=2, name="second")])
        session.commit()
    settings = Settings(
        auth_mode="entra", app_env="dev", entra_issuer="https://issuer.example",
        entra_audience="audience", entra_jwks_url="https://issuer.example/keys",
        entra_tenant_map={"first": 1, "second": 2},
    )
    app = create_app()

    def override_session():
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_settings] = lambda: settings
    monkeypatch.setattr(session_module, "SessionLocal", factory)
    with TestClient(app) as client:
        yield private, settings, client, factory
    engine.dispose()
    jwks_client.cache_clear()


def token(private, settings, **overrides):
    now = datetime.now(UTC)
    claims = {
        "iss": settings.entra_issuer, "aud": settings.entra_audience,
        "exp": now + timedelta(minutes=5), "nbf": now - timedelta(seconds=1),
        "tid": "first", "oid": "identity", "roles": ["CloudOps.CloudAdmin"],
    }
    claims.update(overrides)
    return jwt.encode(claims, private, algorithm="RS256", headers={"kid": "fixture"})


def headers(value):
    scheme = "Bearer"
    return {"Authorization": f"{scheme} {value}"}


def test_provision_role_refresh_and_denial_audit(identity, caplog):
    private, settings, client, factory = identity
    first = token(private, settings)
    response = client.get("/api/v1/me", headers=headers(first))
    assert response.status_code == 200 and response.json()["role"] == "operator"
    local_id = response.json()["user_id"]
    response = client.get("/api/v1/me", headers=headers(token(
        private, settings, roles=["CloudOps.ApprovalAdmin"],
    )))
    assert response.json()["user_id"] == local_id and response.json()["role"] == "admin"
    no_role = token(private, settings, roles=[])
    assert client.get("/api/v1/me", headers=headers(no_role)).status_code == 403
    with factory() as session:
        user = session.get(User, local_id)
        assert user.external_id == "identity" and user.auth_disabled
        rows = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
        assert rows[-1].event_type == "auth.failure" and rows[-1].tenant_id == 1
        assert rows[-1].actor_user_id == local_id and rows[-1].details["auth"] == "entra"
    assert first not in caplog.text and no_role not in caplog.text


@pytest.mark.parametrize("change", ["issuer", "audience", "expired", "nbf", "signature",
                                   "unknown_kid", "unknown_tenant", "malformed"])
def test_invalid_tokens_are_not_tenant_audited(identity, caplog, change):
    private, settings, client, factory = identity
    overrides = {
        "issuer": {"iss": "wrong"}, "audience": {"aud": "wrong"},
        "expired": {"exp": datetime.now(UTC) - timedelta(minutes=1)},
        "nbf": {"nbf": datetime.now(UTC) + timedelta(minutes=1)},
        "unknown_tenant": {"tid": "unknown"},
    }
    value = token(private, settings, **overrides.get(change, {}))
    if change == "signature":
        value = token(rsa.generate_private_key(public_exponent=65537, key_size=2048), settings)
    if change == "unknown_kid":
        value = jwt.encode({"iss": settings.entra_issuer}, private, algorithm="RS256",
                           headers={"kid": "unknown"})
    if change == "malformed":
        value = "not-a-token"
    response = client.get("/api/v1/me", headers=headers(value))
    assert response.status_code == 401
    assert value not in response.text and value not in caplog.text
    assert "auth.failure" in caplog.text
    with factory() as session:
        assert session.scalars(select(AuditLog)).all() == []


def test_tenant_scoped_audit_and_redaction(identity):
    private, settings, client, factory = identity
    placeholder = secrets.token_hex(16)
    admin = token(private, settings, roles=["CloudOps.ApprovalAdmin"])
    viewer = token(private, settings, roles=["CloudOps.Reader"], oid="viewer")
    other = token(private, settings, roles=["CloudOps.ApprovalAdmin"], tid="second")
    assert client.get("/api/v1/me", headers=headers(admin)).status_code == 200
    with factory() as session:
        record_audit(session, tenant_id=1, actor_user_id=None, event_type="test",
                     action="change", outcome="success",
                     details={"password": placeholder, "nested": {"api_key": placeholder}})
        record_audit(session, tenant_id=2, actor_user_id=None, event_type="test",
                     action="change", outcome="success", details={"marker": "other-tenant"})
    assert client.get("/api/audit-logs", headers=headers(viewer)).status_code == 403
    response = client.get("/api/audit-logs?event_type=test", headers=headers(admin))
    assert response.status_code == 200 and response.json()["total"] == 1
    assert placeholder not in response.text and "other-tenant" not in response.text
    assert client.get("/api/audit-logs?event_type=test", headers=headers(other)).json()["total"] == 1


def test_rate_limit(identity, monkeypatch):
    private, settings, client, factory = identity
    class FakeRedis:
        count = 0

        def eval(self, *args):
            self.count += 1
            return self.count, 40

    fake = FakeRedis()
    settings.redis_url = "redis://example"
    settings.rate_limit = 1
    monkeypatch.setattr("app.core.rate_limit.redis_client", lambda _: fake)
    credential = headers(token(private, settings))
    assert client.get("/api/v1/me", headers=credential).status_code == 200
    response = client.get("/api/v1/me", headers=credential)
    assert response.status_code == 429 and response.headers["retry-after"] == "40"
    with factory() as session:
        assert len(session.scalars(select(AuditLog)).all()) == 1


@pytest.mark.parametrize(("permission", "role", "allowed"), [
    (permission, role, role in roles) for permission, roles in PERMISSIONS.items() for role in Role
])
def test_permission_matrix(permission, role, allowed):
    from fastapi import HTTPException

    from app.auth.dependencies import Principal, require_permission

    principal = Principal(user_id=1, tenant_id=1, role=role)
    if allowed:
        assert require_permission(permission)(principal) == principal
    else:
        with pytest.raises(HTTPException) as exc:
            require_permission(permission)(principal)
        assert exc.value.status_code == 403


def test_concurrent_provisioning(identity):
    _, _, _, factory = identity
    barrier = Barrier(2, timeout=10)
    thread_state = local()

    def synchronize(conn, cursor, statement, parameters, context, executemany):
        if "FROM users" in statement and not getattr(thread_state, "waited", False):
            thread_state.waited = True
            barrier.wait()

    engine = factory.kw["bind"]
    event.listen(engine, "before_cursor_execute", synchronize)

    def provision(_):
        with factory() as session:
            return provision_user(session, 1, "concurrent", Role.operator).id

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            ids = list(pool.map(provision, range(2)))
    finally:
        event.remove(engine, "before_cursor_execute", synchronize)
    assert ids[0] == ids[1]
    with factory() as session:
        assert len(session.scalars(select(User).where(User.external_id == "concurrent")).all()) == 1


def test_investigation_worker_uses_provisioned_identity(identity, monkeypatch):
    private, settings, client, factory = identity
    queued = []
    seen = []
    monkeypatch.setattr(worker.run_investigation_task, "delay", queued.append)
    monkeypatch.setattr(worker, "get_ai_provider", lambda _: object())

    def run(question, context, provider, **kwargs):
        seen.append(context.principal)
        return InvestigationResult(status="completed")

    monkeypatch.setattr(worker, "run_investigation", run)
    response = client.post("/api/investigations", headers=headers(token(private, settings)),
                           json={"question": "Investigate"})
    assert response.status_code == 202
    worker.run_investigation_task(queued[0])
    with factory() as session:
        item = session.get(Investigation, queued[0])
        assert item.status == "completed" and item.created_by == seen[0].user_id
    assert seen[0].role == Role.operator and seen[0].tenant_id == 1


def test_log_and_api_response_redaction(identity, caplog):
    _, _, client, _ = identity
    placeholder = secrets.token_hex(16)
    spaced_placeholder = placeholder + " with spaces"

    @client.app.get("/redaction-example")
    def example():
        logging.getLogger("test.redaction").warning("access_token=%s", placeholder)
        logging.getLogger("test.redaction").warning("%s", {"password": placeholder})
        logging.getLogger("test.redaction").warning("%s", str({"password": spaced_placeholder}))
        return {"settings": {"private": placeholder}, "text": "token=" + placeholder}

    response = client.get("/redaction-example")
    assert response.status_code == 200
    assert placeholder not in response.text and placeholder not in caplog.text


def test_mapping_rejects_multiple_external_tenants_for_one_local_tenant():
    with pytest.raises(ValueError):
        Settings(entra_tenant_map={"first": 1, "second": 1})


def test_redaction_handles_escaped_and_unterminated_values():
    key = "pass" + "word"
    quoted = key + '="' + "secret-value" + '\\" here"'
    unterminated = key + '="' + "\\!" * 10000 + "secret-value"
    assert "secret-value" not in redact(quoted)
    assert "secret-value" not in redact(unterminated)


def test_dev_auth_refused_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_MODE", "dev")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError):
            create_app()
    finally:
        get_settings.cache_clear()
