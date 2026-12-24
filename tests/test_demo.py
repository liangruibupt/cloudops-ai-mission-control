import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from app.core.config import Settings
from app.persistence.models import User

ROOT = Path(__file__).resolve().parents[1]


def run_module(module, env, *args):
    return subprocess.run(
        [sys.executable, "-m", module, *args],
        cwd=ROOT, env=env, capture_output=True, text=True, check=False,
    )


def test_demo_seed_and_token_cli(tmp_path):
    url = f"sqlite:///{tmp_path / 'demo.db'}"
    env = {**os.environ, "DATABASE_URL": url, "APP_ENV": "development",
           "AUTH_MODE": "dev", "DEV_AUTH_SECRET": "test-secret",
           "DEMO_SEED_USERS": "true"}
    for _ in range(2):
        result = run_module("app.simulation", env, "seed", "--seed", "42", "--if-empty")
        assert result.returncode == 0, result.stderr
    engine = create_engine(url)
    with engine.connect() as connection:
        users = connection.execute(
            select(User.tenant_id, User.external_id, User.role).order_by(User.external_id)
        ).all()
    assert [(tenant, name, role.value) for tenant, name, role in users] == [
        (1, "demo:approval-admin", "admin"),
        (1, "demo:operator", "operator"),
        (1, "demo:requester", "operator"),
        (2, "demo:tenant2", "viewer"),
        (1, "demo:viewer", "viewer"),
    ]
    result = run_module("app.auth.dev_token", env, "--user", "operator", "--ttl", "60")
    assert result.returncode == 0, result.stderr
    from app.auth.dev import verify_dev_token

    user_id = verify_dev_token(result.stdout.strip(), Settings(app_env="development",
                                                               dev_auth_secret="test-secret"))
    with engine.connect() as connection:
        assert connection.scalar(select(User.external_id).where(User.id == user_id)) == "demo:operator"
    assert run_module("app.auth.dev_token", env, "--user", "operator",
                      "--ttl", "86401").returncode != 0
    env["APP_ENV"] = "production"
    assert run_module("app.auth.dev_token", env, "--user", "operator").returncode != 0
    engine.dispose()


@pytest.mark.parametrize(("environment", "mode", "enabled"), [
    ("production", "dev", "true"), ("development", "entra", "true"),
    ("development", "dev", "false"),
])
def test_demo_seeding_disabled(tmp_path, environment, mode, enabled):
    url = f"sqlite:///{tmp_path / 'disabled.db'}"
    env = {**os.environ, "DATABASE_URL": url, "APP_ENV": environment,
           "AUTH_MODE": mode, "DEMO_SEED_USERS": enabled}
    result = run_module("app.simulation", env, "seed", "--seed", "42", "--if-empty")
    assert result.returncode == 0, result.stderr
    engine = create_engine(url)
    with engine.connect() as connection:
        assert connection.execute(select(User.id)).all() == []
    engine.dispose()


def test_cors_is_restricted(monkeypatch):
    from app.core.config import get_settings
    from app.main import create_app

    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", '["http://localhost:3000"]')
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            for origin, expected in [("http://localhost:3000", True),
                                     ("http://untrusted.invalid", False)]:
                response = client.get("/openapi.json", headers={"Origin": origin})
                assert ("access-control-allow-origin" in response.headers) is expected
                response = client.options("/api/v1/me", headers={
                    "Origin": origin, "Access-Control-Request-Method": "GET",
                    "Access-Control-Request-Headers": "authorization",
                })
                assert ("access-control-allow-origin" in response.headers) is expected
    finally:
        get_settings.cache_clear()


def test_local_initialization_refuses_overwrite(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    command = [sys.executable, "-m", "app.auth.init_dev"]
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True,
                            check=False)
    assert result.returncode == 0, result.stderr
    path = tmp_path / ".env"
    original = path.read_text()
    assert path.stat().st_mode & 0o777 == 0o600
    assert "DEMO_SEED_USERS=true\n" in original
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True,
                            check=False)
    assert result.returncode != 0
    assert path.read_text() == original


def test_cors_rejects_wildcards():
    with pytest.raises(ValueError):
        Settings(cors_allowed_origins=["*"])
