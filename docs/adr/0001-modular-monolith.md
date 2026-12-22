# ADR 0001: Modular monolith

## Context

The backend needs clear boundaries for cloud operations and AI workflows without
the operational complexity of unnecessary distributed services.

## Decision

Build a FastAPI modular monolith with environment-based configuration. The
application factory assembles the API routers. Modules have these boundaries:

- `api`: HTTP routes and request/response handling.
- `domain`: domain concepts and business logic.
- `persistence`: storage interfaces and implementations.
- `cloud`: cloud provider adapters.
- `ai`: AI provider orchestration.
- `workflows`: workflow execution.
- `auth`: authentication.
- `core`: shared application configuration.

The frontend is separate from the backend. Provider credentials are supplied
through the environment rather than stored in code.

## Consequences

Modules can evolve independently within one deployable application, with lower
operational overhead than microservices. Boundaries must be maintained as
features grow; separate services can be considered when they provide measurable
benefits.
