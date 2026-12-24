import json
import math
import random
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from azure.core.exceptions import AzureError

from app.core.config import Settings


class ProviderNotConfigured(RuntimeError):
    """A provider is missing required configuration."""


class ProviderError(RuntimeError):
    """A provider request failed."""


class ProviderTimeout(ProviderError):
    """A provider request timed out."""


class ProviderThrottled(ProviderError):
    """A provider rejected requests due to rate limiting."""


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(slots=True)
class AIResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str | None = None
    usage: Usage = field(default_factory=Usage)


class AIProvider(ABC):
    @abstractmethod
    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> AIResponse: ...


class MockAIProvider(AIProvider):
    def __init__(self, responses: Sequence[str | AIResponse] | None = None):
        self._scripted = responses is not None
        self._responses = iter(responses or ())
        self.received_calls: list[
            tuple[list[dict[str, Any]], list[dict[str, Any]] | None]
        ] = []

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> AIResponse:
        self.received_calls.append((deepcopy(messages), deepcopy(tools)))
        try:
            response = next(self._responses)
        except StopIteration:
            response = (
                "Mock response: " + json.dumps(
                    {"messages": messages, "tools": tools},
                    sort_keys=True,
                    ensure_ascii=False,
                )
                if self._scripted
                else self._default_response(messages, tools)
            )
        return response if isinstance(response, AIResponse) else AIResponse(text=response)

    @staticmethod
    def _default_response(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> AIResponse:
        tool_results = [
            block
            for message in messages
            if isinstance(message.get("content"), list)
            for block in message["content"]
            if isinstance(block, dict) and block.get("type") == "tool_result"
        ]
        if not tool_results:
            available = {tool.get("name") for tool in tools or []}
            names = (
                "list_cloud_resources", "get_incident_history",
                "query_activity_logs", "query_cloud_metrics",
            )
            calls = [
                ToolCall(f"mock-{name}", name, {})
                for name in names
                if name in available
            ]
            if calls:
                return AIResponse(tool_calls=calls)
            if not any(name in available for name in names):
                return AIResponse(text="Mock response: " + json.dumps(
                    {"messages": messages, "tools": tools},
                    sort_keys=True,
                    ensure_ascii=False,
                ))

        labels = {
            "resource": "resource record",
            "incident": "incident record",
            "activity": "activity record",
            "metric": "metric sample",
            "evidence": "stored evidence record",
        }
        by_kind: dict[str, list[str]] = {}
        for block in tool_results:
            content = block.get("content")
            if not isinstance(content, str):
                continue
            payload = content.removeprefix("<untrusted_tool_result>\n")
            payload = payload.removesuffix("\n</untrusted_tool_result>")
            try:
                evidence_ids = json.loads(payload).get("evidence_ids", [])
            except (AttributeError, json.JSONDecodeError):
                continue
            for evidence_id in evidence_ids:
                if not isinstance(evidence_id, str) or ":" not in evidence_id:
                    continue
                kind = evidence_id.split(":", 1)[0]
                if kind in labels:
                    kind_ids = by_kind.setdefault(kind, [])
                    if evidence_id not in kind_ids and len(kind_ids) < 3:
                        kind_ids.append(evidence_id)

        observations = [
            {
                "text": f"A tenant-scoped {labels[kind]} was returned by a read-only query.",
                "evidence_ids": [evidence_id],
            }
            for kind, ids in by_kind.items()
            for evidence_id in ids
        ]
        timeline = [
            item for item in observations
            if item["evidence_ids"][0].startswith(("activity:", "metric:"))
        ]
        citations = [item["evidence_ids"][0] for item in observations]
        hypothesis = (
            {
                "text": "The returned records do not confirm a root cause.",
                "evidence_ids": citations,
            }
            if citations
            else None
        )
        return AIResponse(text=json.dumps({
            "timeline": timeline,
            "observations": observations,
            "hypotheses": [hypothesis] if hypothesis else [],
            "root_cause_hypothesis": hypothesis,
            "confidence": "low",
            "missing_evidence": (
                ["The deterministic mock does not infer a cause beyond the returned records."]
                if citations else ["No tenant-scoped evidence records were returned."]
            ),
            "next_steps": ["Review the returned records for additional context."],
        }))


class _AnthropicMessagesProvider(AIProvider):
    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        max_attempts: int = 3,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] | None = None,
    ):
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least one")
        self._client = client or httpx.Client(timeout=30.0)
        self._max_attempts = max_attempts
        self._sleep = sleep
        self._jitter = jitter or (lambda: random.random() * 0.25)

    def _post(
        self,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
        unauthorized_retry: Callable[[dict[str, str]], dict[str, str] | None] | None = None,
    ) -> AIResponse:
        attempt = 0
        auth_retries = 0
        last_timeout = False
        last_status = None
        while attempt < self._max_attempts:
            response = None
            last_timeout = False
            last_status = None
            while True:
                try:
                    response = self._client.post(url, headers=headers, json=payload)
                except httpx.TimeoutException:
                    last_timeout = True
                    break
                except httpx.RequestError:
                    break

                last_status = response.status_code
                if last_status == 401 and unauthorized_retry and auth_retries < 2:
                    updated_headers = unauthorized_retry(headers)
                    if updated_headers is not None:
                        headers = updated_headers
                        auth_retries += 1
                        continue
                break

            if response is not None:
                if last_status < 400:
                    return self._normalize_response(response)
                if last_status != 429 and not 500 <= last_status < 600:
                    raise ProviderError(
                        f"Provider request failed with status {last_status}"
                    )

            if attempt + 1 < self._max_attempts:
                retry_after = (
                    self._retry_after_seconds(response)
                    if response is not None and last_status == 429
                    else None
                )
                delay = (
                    retry_after
                    if retry_after is not None
                    else min(2**attempt + max(0.0, self._jitter()), 30.0)
                )
                self._sleep(delay)
            attempt += 1

        if last_timeout:
            raise ProviderTimeout("Provider request timed out") from None
        if last_status == 429:
            raise ProviderThrottled("Provider rate limit exceeded") from None
        raise ProviderError("Provider request failed") from None

    @staticmethod
    def _message_payload(messages: list[dict[str, Any]]) -> dict[str, Any]:
        system = [message["content"] for message in messages if message.get("role") == "system"]
        payload: dict[str, Any] = {
            "messages": [message for message in messages if message.get("role") != "system"],
        }
        if system:
            payload["system"] = "\n\n".join(system)
        return payload

    @staticmethod
    def _retry_after_seconds(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if value is None:
            return None
        try:
            return max(0.0, float(int(value)))
        except (OverflowError, ValueError):
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                delay = retry_at.timestamp() - time.time()
                return max(0.0, delay) if math.isfinite(delay) else None
            except (OverflowError, TypeError, ValueError):
                return None

    @staticmethod
    def _normalize_response(response: httpx.Response) -> AIResponse:
        try:
            data = response.json()
            content = data.get("content", [])
            if any(
                block.get("type") == "tool_use"
                and not isinstance(block.get("input", {}), dict)
                for block in content
            ):
                raise ValueError("Invalid tool arguments")
            text = "".join(
                block["text"]
                for block in content
                if block.get("type") == "text" and isinstance(block.get("text"), str)
            )
            tool_calls = [
                ToolCall(
                    id=block["id"],
                    name=block["name"],
                    arguments=block.get("input", {}),
                )
                for block in content
                if block.get("type") == "tool_use"
            ]
            usage = data.get("usage") or {}
            return AIResponse(
                text=text,
                tool_calls=tool_calls,
                stop_reason=data.get("stop_reason"),
                usage=Usage(
                    input_tokens=usage.get("input_tokens", 0),
                    output_tokens=usage.get("output_tokens", 0),
                ),
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            raise ProviderError("Provider returned an invalid response") from None


class AnthropicProvider(_AnthropicMessagesProvider):
    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        max_attempts: int = 3,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] | None = None,
    ):
        if not settings.anthropic_api_key or not settings.anthropic_api_key.strip():
            raise ProviderNotConfigured("Anthropic requires ANTHROPIC_API_KEY")
        super().__init__(
            client=client, max_attempts=max_attempts, sleep=sleep, jitter=jitter
        )
        self._api_key = settings.anthropic_api_key
        self._model = settings.anthropic_model

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> AIResponse:
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
        }
        payload: dict[str, Any] = {
            "model": self._model,
            "max_tokens": 1024,
            **self._message_payload(messages),
        }
        if tools:
            payload["tools"] = tools
        return self._post("https://api.anthropic.com/v1/messages", headers, payload)


class FoundryClaudeProvider(_AnthropicMessagesProvider):
    _SCOPE = "https://cognitiveservices.azure.com/.default"

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        credential: Any | None = None,
        max_attempts: int = 3,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] | None = None,
    ):
        required = {
            "FOUNDRY_ENDPOINT": settings.foundry_endpoint,
            "FOUNDRY_DEPLOYMENT": settings.foundry_deployment,
        }
        missing = [name for name, value in required.items() if not value or not value.strip()]
        if missing:
            raise ProviderNotConfigured("Foundry requires " + ", ".join(missing))
        super().__init__(
            client=client, max_attempts=max_attempts, sleep=sleep, jitter=jitter
        )
        self._endpoint = settings.foundry_endpoint.rstrip("/")
        self._deployment = settings.foundry_deployment
        self._api_key = settings.foundry_api_key
        self._credential = credential
        self._token: str | None = None
        self._token_expires_on = 0
        self._token_lock = threading.Lock()

    def _get_credential(self):
        if self._credential is None:
            from azure.identity import DefaultAzureCredential

            self._credential = DefaultAzureCredential()
        return self._credential

    def _auth_headers(self) -> dict[str, str]:
        try:
            with self._token_lock:
                if self._token and self._token_expires_on > time.time() + 300:
                    token = self._token
                else:
                    access_token = self._get_credential().get_token(self._SCOPE)
                    token = access_token.token
                    self._token = token
                    self._token_expires_on = access_token.expires_on
            return {"Authorization": "Bearer " + token}
        except (AzureError, RuntimeError):
            if self._api_key and self._api_key.strip():
                return {"api-key": self._api_key}
            raise ProviderError("Foundry authentication failed") from None

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
    ) -> AIResponse:
        url = (
            self._endpoint
            if self._endpoint.endswith("/v1/messages")
            else f"{self._endpoint}/v1/messages"
        )
        headers = {
            **self._auth_headers(),
            "anthropic-version": "2023-06-01",
        }
        payload: dict[str, Any] = {
            "model": self._deployment,
            "max_tokens": 1024,
            **self._message_payload(messages),
        }
        if tools:
            payload["tools"] = tools

        token_refresh_attempted = False
        api_key_attempted = "api-key" in headers

        def retry_unauthorized(current_headers: dict[str, str]) -> dict[str, str] | None:
            nonlocal token_refresh_attempted, api_key_attempted
            if "Authorization" not in current_headers:
                return None
            if not token_refresh_attempted:
                token_refresh_attempted = True
                with self._token_lock:
                    self._token = None
                    self._token_expires_on = 0
                try:
                    refreshed_headers = self._auth_headers()
                except ProviderError:
                    refreshed_headers = {}
                if refreshed_headers:
                    api_key_attempted = "api-key" in refreshed_headers
                    return {
                        **refreshed_headers,
                        "anthropic-version": "2023-06-01",
                    }
            if (
                not api_key_attempted
                and self._api_key
                and self._api_key.strip()
            ):
                api_key_attempted = True
                return {
                    "api-key": self._api_key,
                    "anthropic-version": "2023-06-01",
                }
            return None

        return self._post(url, headers, payload, unauthorized_retry=retry_unauthorized)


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
