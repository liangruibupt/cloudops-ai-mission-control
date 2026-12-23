# 0002: Abstract AI providers

## Decision

Use the `AIProvider` interface and select the provider from settings. The default
mock is deterministic; Anthropic and Foundry Claude providers call their
configured HTTP endpoints and normalize responses and tool calls.

## Consequences

The orchestrator can use a common interface and tests can use the mock without
network access. Real providers require configuration and incur external service
availability, latency and cost. See [architecture](../architecture.md).
