import json
from abc import ABC, abstractmethod
from typing import Any

from app.core.config import Settings


class ProviderNotConfigured(RuntimeError):
    """A provider is missing required configuration."""


class AIProvider(ABC):
    @abstractmethod
    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> str: ...


class MockAIProvider(AIProvider):
    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> str:
        return "Mock response: " + json.dumps(
            {"messages": messages, "tools": tools}, sort_keys=True, ensure_ascii=False
        )


class AnthropicProvider(AIProvider):
    def __init__(self, settings: Settings):
        if not settings.anthropic_api_key or not settings.anthropic_api_key.strip():
            raise ProviderNotConfigured("Anthropic requires ANTHROPIC_API_KEY")
        self.settings = settings

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> str:
        raise NotImplementedError("Anthropic provider is not implemented in Phase 1")


class FoundryClaudeProvider(AIProvider):
    def __init__(self, settings: Settings):
        required = {
            "FOUNDRY_ENDPOINT": settings.foundry_endpoint,
            "FOUNDRY_API_KEY": settings.foundry_api_key,
            "FOUNDRY_DEPLOYMENT": settings.foundry_deployment,
        }
        missing = [name for name, value in required.items() if not value or not value.strip()]
        if missing:
            raise ProviderNotConfigured("Foundry requires " + ", ".join(missing))
        self.settings = settings

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> str:
        raise NotImplementedError("Foundry Claude provider is not implemented in Phase 1")


def get_ai_provider(settings: Settings) -> AIProvider:
    providers = {
        "mock": MockAIProvider,
        "anthropic": AnthropicProvider,
        "foundry": FoundryClaudeProvider,
    }
    try:
        provider = providers[settings.ai_provider]
    except KeyError:
        raise ValueError(f"Unknown AI provider: {settings.ai_provider!r}") from None
    if provider is MockAIProvider:
        return provider()
    return provider(settings)
