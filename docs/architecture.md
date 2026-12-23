# Architecture

The application is a [modular monolith](adr/0001-modular-monolith.md). This
diagram describes the implemented components, not a deployment prescription.

```mermaid
flowchart LR
    Browser[Browser] --> Web[Next.js web UI]
    Browser --> API[FastAPI routers]
    Web --> Browser
    API --> Auth[Authentication, roles, tenant scope]
    API --> Domain[Incident, cost and approval services]
    API --> DB[(SQL database)]
    Domain --> DB
    Domain --> Cloud[Cloud adapter]
    API --> Queue[Redis / Celery broker]
    Queue --> Worker[Celery worker]
    Worker --> Domain
    Worker --> Agent[AI orchestrator and tools]
    Agent --> AI[Mock or configured AI provider]
    Agent --> Cloud
    Agent --> DB
    Cloud --> DB
    Cloud --> SDK[Azure or AWS SDK]
    Beat[Optional Celery beat] --> Queue
    API -. polling SSE .-> Browser
```

SQLAlchemy models are shared by API and workers; Alembic manages schema
upgrades. Cloud simulation is database-backed; Azure and AWS use SDKs for
supported reads. The mock AI provider is the default. The synchronous incident
investigation is separate from the queued AI investigation. SSE streams poll
persisted state, not the broker. Redis also supports rate limiting when
configured. Celery beat is not started by Compose and is needed for periodic
recovery; see [failure recovery](failure-recovery.md) and
[automation](automation.md).

Compose starts PostgreSQL, Redis, API, worker and web. **The supplied worker
does not receive the API's `DATABASE_URL`**, so it defaults to its own SQLite
database, not Compose PostgreSQL. Queued work requires a shared database
configuration for API and worker; the Compose stack as supplied is not an
end-to-end queued-work demo.

See the [ERD](erd.md), [API reference](api.md),
[event correlation](event-correlation.md), [dashboard](dashboard.md),
[investigation engine](investigation-engine.md), [cost intelligence](cost-intelligence.md),
[cloud identities](cloud-identities.md), and [development authentication](auth-dev.md).
Decisions: [AI providers](adr/0002-ai-providers.md),
[Celery and SSE](adr/0003-celery-sse.md),
[approval and automation](adr/0004-approval-automation.md),
[tenancy](adr/0005-tenancy.md), and [keyless cloud identity](adr/0006-cloud-identity.md).
