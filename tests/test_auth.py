from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth.dependencies import (
    Principal,
    get_tenant_context,
    require_role,
    scoped_select,
)
from app.auth.dev import mint_dev_token
from app.core.config import Settings, get_settings
from app.main import create_app
from app.persistence.base import Base
from app.persistence.models import Role, Tenant, User
from app.persistence.session import get_session


@pytest.fixture
def auth_setup():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                User(id=1, tenant=Tenant(id=1, name="first"), role=Role.viewer),
                User(id=2, tenant=Tenant(id=2, name="second"), role=Role.admin),
            ]
        )
        session.commit()

    settings = Settings(app_env="dev", dev_auth_secret="test-only-secret")
    app = create_app()

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_settings] = lambda: settings

    operator_role = require_role(Role.operator)

    @app.get("/operator")
    def operator(principal: Annotated[Principal, Depends(operator_role)]):
        return principal

    @app.get("/tenant")
    def tenant(tenant_id: Annotated[int, Depends(get_tenant_context)]):
        return {"tenant_id": tenant_id}

    with TestClient(app) as client:
        yield client, settings, engine
    engine.dispose()


def headers(settings, user_id=1):
    return authorization(mint_dev_token(user_id, settings=settings))


def authorization(token):
    scheme = "Bearer"
    return {"Authorization": f"{scheme} {token}"}


def test_me_and_tenant_context(auth_setup):
    client, settings, _ = auth_setup
    assert client.get("/api/v1/me", headers=headers(settings)).json() == {
        "user_id": 1,
        "tenant_id": 1,
        "role": "viewer",
    }
    assert client.get("/tenant", headers=headers(settings)).json() == {"tenant_id": 1}


def test_missing_invalid_tampered_expired_and_unknown_tokens(auth_setup, monkeypatch):
    client, settings, _ = auth_setup
    token = mint_dev_token(1, settings=settings)
    invalid_headers = [
        {},
        {"Authorization": "Basic abc"},
        authorization("invalid"),
        authorization(f"2.{token.split('.', 1)[1]}"),
        authorization(token[:-1] + ("0" if token[-1] != "0" else "1")),
        headers(settings, user_id=999),
    ]
    for header in invalid_headers:
        response = client.get("/api/v1/me", headers=header)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"

    monkeypatch.setattr("app.auth.dev.time.time", lambda: int(token.split(".")[1]))
    assert client.get("/api/v1/me", headers=authorization(token)).status_code == 401


@pytest.mark.parametrize(
    ("role", "minimum", "expected"),
    [
        (role, minimum, 200 if list(Role).index(role) >= list(Role).index(minimum) else 403)
        for role in Role
        for minimum in Role
    ],
)
def test_role_order(auth_setup, role, minimum, expected):
    client, settings, engine = auth_setup
    with Session(engine) as session:
        session.get(User, 1).role = role
        session.commit()

    app: FastAPI = client.app
    app.add_api_route(
        "/role-check", lambda: {"ok": True}, dependencies=[Depends(require_role(minimum))]
    )
    assert client.get("/role-check", headers=headers(settings)).status_code == expected
    assert client.get("/role-check").status_code == 401


def test_current_user_role_and_tenant_are_loaded_from_database(auth_setup):
    client, settings, engine = auth_setup
    token_headers = headers(settings)
    assert client.get("/operator", headers=token_headers).status_code == 403
    with Session(engine) as session:
        user = session.get(User, 1)
        user.role = Role.operator
        user.tenant_id = 2
        session.commit()
    assert client.get("/operator", headers=token_headers).status_code == 200
    assert client.get("/tenant", headers=token_headers).json() == {"tenant_id": 2}
    with Session(engine) as session:
        session.delete(session.get(User, 1))
        session.commit()
    assert client.get("/api/v1/me", headers=token_headers).status_code == 401


def test_scoped_select_limits_each_tenant(auth_setup):
    _, _, engine = auth_setup
    with Session(engine) as session:
        for user_id in (1, 2):
            principal = Principal(user_id=user_id, tenant_id=user_id, role=Role.viewer)
            assert [user.id for user in session.scalars(scoped_select(User, principal))] == [user_id]
        with pytest.raises(ValueError):
            scoped_select(Tenant, principal)


@pytest.mark.parametrize(
    ("environment", "secret"),
    [(None, None), ("dev", None), ("production", None), ("production", "test-only-secret")],
)
def test_dev_auth_fails_closed(auth_setup, environment, secret):
    client, settings, _ = auth_setup
    token = mint_dev_token(1, settings=settings)
    settings.app_env = environment
    settings.dev_auth_secret = secret
    assert client.get("/api/v1/me", headers=authorization(token)).status_code == 401
    with pytest.raises(ValueError):
        mint_dev_token(1, settings=settings)


@pytest.mark.parametrize("user_id,expires_in", [(0, 1), (-1, 1), (1, 0), (1, 86401)])
def test_token_mint_rejects_invalid_inputs(auth_setup, user_id, expires_in):
    _, settings, _ = auth_setup
    with pytest.raises(ValueError):
        mint_dev_token(user_id, expires_in=expires_in, settings=settings)
