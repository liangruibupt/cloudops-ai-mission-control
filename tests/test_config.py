import json

import pytest

from app.core.config import Settings, get_settings


@pytest.fixture(autouse=True)
def clear_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_settings_defaults(monkeypatch):
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)

    settings = Settings()

    assert settings.model_dump() == {
        "database_url": "sqlite:///./cloudops.db",
        "redis_url": None,
        "app_env": None,
        "dev_auth_secret": None,
        "auth_mode": "dev",
        "demo_seed_users": False,
        "cors_allowed_origins": [],
        "entra_issuer": None,
        "entra_audience": None,
        "entra_jwks_url": None,
        "entra_tenant_map": {},
        "entra_reader_role": "CloudOps.Reader",
        "entra_cloud_admin_role": "CloudOps.CloudAdmin",
        "entra_approval_admin_role": "CloudOps.ApprovalAdmin",
        "rate_limit": 120,
        "rate_limit_window": 60,
        "ai_provider": "mock",
        "anthropic_api_key": None,
        "anthropic_model": "claude-sonnet-4-5-20250929",
        "foundry_endpoint": None,
        "foundry_api_key": None,
        "foundry_deployment": None,
        "agent_max_seconds": 60.0,
        "agent_max_tool_calls": 12,
        "agent_max_tokens": 20000,
        "investigation_sse_poll_interval": 1.0,
        "cloud_provider": "simulation",
        "azure_subscription_id": None,
        "aws_region": None,
    }


def test_settings_environment_overrides_and_cache(monkeypatch):
    values = {name: f"test-{name}" for name in Settings.model_fields}
    values.update(agent_max_seconds=15.5, agent_max_tool_calls=3, agent_max_tokens=1000,
                  investigation_sse_poll_interval=0.25, auth_mode="entra",
                  demo_seed_users=True, cors_allowed_origins=["http://localhost:3000"],
                  entra_tenant_map={"example": 1}, rate_limit=42, rate_limit_window=10,
                  cloud_provider="aws",
                  azure_subscription_id="test-subscription", aws_region="test-region")
    for name, value in values.items():
        monkeypatch.setenv(
            name.upper(), json.dumps(value) if isinstance(value, (dict, list)) else str(value)
        )

    settings = get_settings()
    assert settings.model_dump() == values
    monkeypatch.setenv("AI_PROVIDER", "changed")
    assert get_settings() is settings
    get_settings.cache_clear()
    assert get_settings().ai_provider == "changed"
