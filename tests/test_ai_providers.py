import pytest

from app.ai import (
    AIProvider,
    AnthropicProvider,
    FoundryClaudeProvider,
    MockAIProvider,
    ProviderNotConfigured,
    get_ai_provider,
)
from app.core.config import Settings


@pytest.fixture(autouse=True)
def clear_provider_environment(monkeypatch):
    for name in (
        "AI_PROVIDER",
        "ANTHROPIC_API_KEY",
        "FOUNDRY_ENDPOINT",
        "FOUNDRY_API_KEY",
        "FOUNDRY_DEPLOYMENT",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize(
    ("name", "provider_class", "environment"),
    [
        ("mock", MockAIProvider, {}),
        ("anthropic", AnthropicProvider, {"ANTHROPIC_API_KEY": "test-value"}),
        (
            "foundry",
            FoundryClaudeProvider,
            {
                "FOUNDRY_ENDPOINT": "https://example.invalid",
                "FOUNDRY_API_KEY": "test-value",
                "FOUNDRY_DEPLOYMENT": "test-deployment",
            },
        ),
    ],
)
def test_ai_provider_contract(name, provider_class, environment, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", name)
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    settings = Settings()
    provider = get_ai_provider(settings)
    assert isinstance(provider, AIProvider)
    assert isinstance(provider, provider_class)
    for key, value in environment.items():
        assert getattr(settings, key.lower()) == value
    if name == "mock":
        assert provider.complete([{"role": "user", "content": "hello"}])
    else:
        with pytest.raises(NotImplementedError, match="Phase 1"):
            provider.complete([{"role": "user", "content": "hello"}])


def test_mock_is_default_and_deterministic():
    provider = get_ai_provider(Settings())
    assert isinstance(provider, MockAIProvider)
    messages = [{"role": "user", "content": "hello"}]
    tools = [{"name": "lookup", "description": "test"}]
    response = provider.complete(messages, tools)
    assert response == provider.complete(messages, tools)
    assert response == provider.complete(messages, [{"description": "test", "name": "lookup"}])
    assert "hello" in response
    assert response != provider.complete([{"role": "user", "content": "goodbye"}], tools)
    assert response != provider.complete(messages)


@pytest.mark.parametrize(
    ("name", "environment", "missing"),
    [
        ("anthropic", {}, "ANTHROPIC_API_KEY"),
        ("anthropic", {"ANTHROPIC_API_KEY": "  "}, "ANTHROPIC_API_KEY"),
        ("foundry", {}, "FOUNDRY_ENDPOINT"),
        ("foundry", {"FOUNDRY_ENDPOINT": "https://example.invalid"}, "FOUNDRY_API_KEY"),
        (
            "foundry",
            {"FOUNDRY_ENDPOINT": "https://example.invalid", "FOUNDRY_API_KEY": "test"},
            "FOUNDRY_DEPLOYMENT",
        ),
    ],
)
def test_stubs_require_configuration(name, environment, missing, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", name)
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ProviderNotConfigured, match=missing):
        get_ai_provider(Settings())


def test_unknown_ai_provider_is_rejected(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "unknown")
    with pytest.raises(ValueError, match="Unknown AI provider"):
        get_ai_provider(Settings())
