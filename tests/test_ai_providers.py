import json
from datetime import UTC, datetime
from email.utils import format_datetime

import httpx
import pytest

from app.ai import (
    AIProvider,
    AIResponse,
    AnthropicProvider,
    FoundryClaudeProvider,
    MockAIProvider,
    ProviderError,
    ProviderNotConfigured,
    ProviderThrottled,
    ProviderTimeout,
    ToolCall,
    Usage,
    get_ai_provider,
)
from app.core.config import Settings


@pytest.fixture(autouse=True)
def clear_provider_environment(monkeypatch):
    for name in (
        "AI_PROVIDER",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_MODEL",
        "FOUNDRY_ENDPOINT",
        "FOUNDRY_API_KEY",
        "FOUNDRY_DEPLOYMENT",
    ):
        monkeypatch.delenv(name, raising=False)


def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _anthropic_response(content, stop_reason="end_turn"):
    return httpx.Response(
        200,
        json={
            "content": content,
            "stop_reason": stop_reason,
            "usage": {"input_tokens": 11, "output_tokens": 7},
        },
    )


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


def test_mock_is_default_and_deterministic():
    provider = get_ai_provider(Settings())
    assert isinstance(provider, MockAIProvider)
    messages = [{"role": "user", "content": "hello"}]
    tools = [{"name": "lookup", "description": "test"}]
    response = provider.complete(messages, tools)
    assert isinstance(response, AIResponse)
    assert response.text == "Mock response: " + json.dumps(
        {"messages": messages, "tools": tools}, sort_keys=True, ensure_ascii=False
    )
    assert response == provider.complete(messages, tools)
    assert response == provider.complete(messages, [{"description": "test", "name": "lookup"}])
    assert "hello" in response.text
    assert response != provider.complete([{"role": "user", "content": "goodbye"}], tools)
    assert response != provider.complete(messages)


def test_mock_uses_scripted_responses_and_records_calls():
    scripted = [
        "first response",
        AIResponse(
            tool_calls=[ToolCall(id="call-1", name="lookup", arguments={"region": "west"})]
        ),
    ]
    provider = MockAIProvider(scripted)
    first_messages = [{"role": "user", "content": "hello"}]
    first_tools = [{"name": "lookup"}]

    assert provider.complete(first_messages, first_tools) == AIResponse(text="first response")
    tool_response = provider.complete([{"role": "user", "content": "find"}])
    assert tool_response.tool_calls == scripted[1].tool_calls
    assert provider.received_calls == [
        (first_messages, first_tools),
        ([{"role": "user", "content": "find"}], None),
    ]


def test_anthropic_normalizes_text_and_tool_calls():
    def handler(request):
        body = json.loads(request.content)
        assert request.url.path == "/v1/messages"
        assert request.headers["x-api-key"] == "anthropic-secret"
        assert body["tools"] == [
            {"name": "lookup", "description": "find it", "input_schema": {"type": "object"}}
        ]
        return _anthropic_response(
            [
                {"type": "text", "text": "Found it"},
                {
                    "type": "tool_use",
                    "id": "tool-1",
                    "name": "lookup",
                    "input": {"region": "west"},
                },
            ],
            stop_reason="tool_use",
        )

    provider = AnthropicProvider(
        Settings(anthropic_api_key="anthropic-secret"),
        client=_client(handler),
    )
    response = provider.complete(
        [{"role": "user", "content": "find it"}],
        [{"name": "lookup", "description": "find it", "input_schema": {"type": "object"}}],
    )

    assert response == AIResponse(
        text="Found it",
        tool_calls=[ToolCall(id="tool-1", name="lookup", arguments={"region": "west"})],
        stop_reason="tool_use",
        usage=Usage(input_tokens=11, output_tokens=7),
    )


def test_anthropic_text_response():
    provider = AnthropicProvider(
        Settings(anthropic_api_key="key"),
        client=_client(lambda request: _anthropic_response([{"type": "text", "text": "hello"}])),
    )

    assert provider.complete([{"role": "user", "content": "hi"}]).text == "hello"


def test_anthropic_retries_throttling_and_succeeds():
    attempts = 0
    delays = []

    def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, text="sensitive response body")
        return _anthropic_response([{"type": "text", "text": "done"}])

    provider = AnthropicProvider(
        Settings(anthropic_api_key="key"),
        client=_client(handler),
        sleep=delays.append,
        jitter=lambda: 0,
    )

    assert provider.complete([{"role": "user", "content": "hi"}]).text == "done"
    assert attempts == 2
    assert delays == [1.0]


def test_anthropic_retries_server_errors():
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, text="temporary failure")
        return _anthropic_response([{"type": "text", "text": "recovered"}])

    provider = AnthropicProvider(
        Settings(anthropic_api_key="key"),
        client=_client(handler),
        sleep=lambda delay: None,
        jitter=lambda: 0,
    )

    assert provider.complete([{"role": "user", "content": "hi"}]).text == "recovered"
    assert attempts == 2


def test_anthropic_retries_transient_network_errors():
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ConnectError("temporary network error", request=request)
        return _anthropic_response([{"type": "text", "text": "recovered"}])

    provider = AnthropicProvider(
        Settings(anthropic_api_key="key"),
        client=_client(handler),
        sleep=lambda delay: None,
        jitter=lambda: 0,
    )

    assert provider.complete([{"role": "user", "content": "hi"}]).text == "recovered"
    assert attempts == 2


@pytest.mark.parametrize(
    ("retry_after", "expected_delay", "clock"),
    [
        ("7", 7.0, None),
        (
            format_datetime(
                datetime(2030, 1, 1, 0, 0, 10, tzinfo=UTC), usegmt=True
            ),
            10.0,
            1_893_456_000,
        ),
    ],
)
def test_anthropic_honors_retry_after_header(
    retry_after, expected_delay, clock, monkeypatch
):
    if clock is not None:
        monkeypatch.setattr("app.ai.providers.time.time", lambda: clock)
    attempts = 0
    delays = []

    def handler(request):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": retry_after})
        return _anthropic_response([{"type": "text", "text": "done"}])

    provider = AnthropicProvider(
        Settings(anthropic_api_key="key"),
        client=_client(handler),
        sleep=delays.append,
        jitter=lambda: 0,
    )

    assert provider.complete([{"role": "user", "content": "hi"}]).text == "done"
    assert delays == [expected_delay]


def test_retry_exhaustion_is_sanitized():
    delays = []
    provider = AnthropicProvider(
        Settings(anthropic_api_key="do-not-leak"),
        client=_client(lambda request: httpx.Response(429, text="do-not-leak")),
        max_attempts=2,
        sleep=delays.append,
        jitter=lambda: 0,
    )

    with pytest.raises(ProviderThrottled) as error:
        provider.complete([{"role": "user", "content": "hi"}])

    assert "do-not-leak" not in str(error.value)
    assert "sensitive response body" not in str(error.value)
    assert delays == [1.0]


def test_timeout_is_retried_then_raises_provider_timeout():
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        raise httpx.TimeoutException("secret timeout detail")

    provider = AnthropicProvider(
        Settings(anthropic_api_key="secret-key"),
        client=_client(handler),
        max_attempts=2,
        sleep=lambda delay: None,
        jitter=lambda: 0,
    )
    with pytest.raises(ProviderTimeout) as error:
        provider.complete([{"role": "user", "content": "hi"}])

    assert attempts == 2
    assert "secret" not in str(error.value)


def test_foundry_uses_cached_entra_token_and_normalizes_response():
    class Credential:
        calls = 0

        def get_token(self, scope):
            self.calls += 1
            assert scope == "https://cognitiveservices.azure.com/.default"
            return type("Token", (), {"token": "entra-secret", "expires_on": 4_102_444_800})()

    credential = Credential()
    requests = []

    def handler(request):
        requests.append(request)
        return _anthropic_response(
            [
                {
                    "type": "tool_use",
                    "id": "tool-2",
                    "name": "lookup",
                    "input": {"id": "resource-1"},
                }
            ],
            stop_reason="tool_use",
        )

    provider = FoundryClaudeProvider(
        Settings(
            foundry_endpoint="https://foundry.example/anthropic",
            foundry_deployment="claude-deployment",
        ),
        client=_client(handler),
        credential=credential,
    )

    first = provider.complete([{"role": "user", "content": "find"}])
    second = provider.complete([{"role": "user", "content": "find again"}])

    assert first.tool_calls == [
        ToolCall(id="tool-2", name="lookup", arguments={"id": "resource-1"})
    ]
    assert second.stop_reason == "tool_use"
    assert credential.calls == 1
    assert all(request.headers["authorization"].startswith("Bearer ") for request in requests)
    assert all(request.url.path == "/anthropic/v1/messages" for request in requests)
    assert all("entra-secret" not in request.url.query.decode() for request in requests)


def test_foundry_refreshes_an_expiring_entra_token(monkeypatch):
    now = [1_000.0]
    monkeypatch.setattr("app.ai.providers.time.time", lambda: now[0])

    class Credential:
        calls = 0

        def get_token(self, scope):
            self.calls += 1
            return type(
                "Token",
                (),
                {"token": f"token-{self.calls}", "expires_on": now[0] + 600},
            )()

    credential = Credential()
    provider = FoundryClaudeProvider(
        Settings(
            foundry_endpoint="https://foundry.example",
            foundry_deployment="deployment",
        ),
        client=_client(lambda request: _anthropic_response([])),
        credential=credential,
    )

    provider.complete([{"role": "user", "content": "first"}])
    now[0] += 301
    provider.complete([{"role": "user", "content": "second"}])

    assert credential.calls == 2


def test_foundry_refreshes_a_rejected_entra_token():
    class Credential:
        calls = 0

        def get_token(self, scope):
            self.calls += 1
            return type(
                "Token",
                (),
                {"token": f"token-{self.calls}", "expires_on": 4_102_444_800},
            )()

    credential = Credential()
    authorization_values = []

    def handler(request):
        authorization_values.append(request.headers["authorization"])
        if len(authorization_values) == 1:
            return httpx.Response(401, text="expired token")
        return _anthropic_response([{"type": "text", "text": "ok"}])

    provider = FoundryClaudeProvider(
        Settings(
            foundry_endpoint="https://foundry.example",
            foundry_deployment="deployment",
        ),
        client=_client(handler),
        credential=credential,
        sleep=lambda delay: None,
    )

    assert provider.complete([{"role": "user", "content": "hi"}]).text == "ok"
    assert credential.calls == 2
    assert authorization_values[0].startswith("Bearer ")
    assert authorization_values[1].startswith("Bearer ")
    assert authorization_values[0] != authorization_values[1]


def test_foundry_falls_back_to_api_key_after_entra_401():
    class Credential:
        calls = 0

        def get_token(self, scope):
            self.calls += 1
            return type(
                "Token",
                (),
                {"token": f"token-{self.calls}", "expires_on": 4_102_444_800},
            )()

    credential = Credential()
    attempts = 0

    def handler(request):
        nonlocal attempts
        attempts += 1
        if "authorization" in request.headers:
            return httpx.Response(401, text="rejected token")
        assert request.headers["api-key"] == "foundry-secret"
        return _anthropic_response([{"type": "text", "text": "ok"}])

    provider = FoundryClaudeProvider(
        Settings(
            foundry_endpoint="https://foundry.example",
            foundry_deployment="deployment",
            foundry_api_key="foundry-secret",
        ),
        client=_client(handler),
        credential=credential,
        sleep=lambda delay: None,
    )

    assert provider.complete([{"role": "user", "content": "hi"}]).text == "ok"
    assert credential.calls == 2
    assert attempts == 3


def test_foundry_falls_back_to_api_key_when_entra_fails():
    class Credential:
        def get_token(self, scope):
            raise RuntimeError("credential contained secret-token")

    def handler(request):
        assert request.headers["api-key"] == "foundry-secret"
        assert "authorization" not in request.headers
        return _anthropic_response([{"type": "text", "text": "ok"}])

    provider = FoundryClaudeProvider(
        Settings(
            foundry_endpoint="https://foundry.example",
            foundry_deployment="deployment",
            foundry_api_key="foundry-secret",
        ),
        client=_client(handler),
        credential=Credential(),
    )
    assert provider.complete([{"role": "user", "content": "hi"}]).text == "ok"


def test_provider_errors_do_not_expose_keys_or_response_body(caplog):
    provider = AnthropicProvider(
        Settings(anthropic_api_key="secret-key"),
        client=_client(lambda request: httpx.Response(500, text="secret-key")),
        max_attempts=1,
    )

    with pytest.raises(ProviderError) as error:
        provider.complete([{"role": "user", "content": "hi"}])

    assert "secret-key" not in str(error.value)
    assert "secret-key" not in caplog.text


@pytest.mark.parametrize(
    ("name", "environment", "missing"),
    [
        ("anthropic", {}, "ANTHROPIC_API_KEY"),
        ("anthropic", {"ANTHROPIC_API_KEY": "  "}, "ANTHROPIC_API_KEY"),
        ("foundry", {}, "FOUNDRY_ENDPOINT"),
        ("foundry", {"FOUNDRY_ENDPOINT": "https://example.invalid"}, "FOUNDRY_DEPLOYMENT"),
    ],
)
def test_provider_configuration_is_validated(name, environment, missing, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", name)
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(ProviderNotConfigured, match=missing):
        get_ai_provider(Settings())


def test_unknown_ai_provider_is_rejected(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "unknown")
    with pytest.raises(ValueError, match="Unknown AI provider"):
        get_ai_provider(Settings())
