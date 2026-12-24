# Threat model

This describes the implemented application, not a production security
certification. See [deployment](deployment.md), [development authentication](auth-dev.md),
[cloud identities](cloud-identities.md), [automation](automation.md), and
[failure recovery](failure-recovery.md).

## Trust boundaries and assets

```mermaid
flowchart LR
    U[User / browser] -->|requests and credentials| API[API: auth, tenant and role checks]
    ID[Entra / dev token issuer] -->|identity claims| API
    API -->|tenant-scoped data and audit| DB[(Postgres)]
    API -->|jobs and rate limits| R[(Redis)]
    R --> W[Worker]
    B[Beat] -->|recovery jobs| R
    W --> DB
    W -->|prompt and untrusted evidence| AI[AI provider]
    W -->|scoped adapter calls| C[Cloud APIs / simulation]
    C -->|untrusted telemetry| W
```

The browser, identity provider, model and cloud APIs are external trust
boundaries; Redis, the database, API and workers are trusted infrastructure.
Assets include tenant data and telemetry, user identities and roles, approval
decisions, audit records, investigation evidence, cloud resources, and
credentials. A compromised worker, database or broker is outside the
protection offered by API authorization. Restrict network and operator access.
The Compose demo uses locally generated signing secrets, and anyone holding a
token can act as that identity. It is intended only for a
trusted local environment, not an exposed service. Keep secrets out of
frontend variables, images and `NEXT_PUBLIC_*`; event-stream token URLs can
appear in logs. CORS limits browser origins, not network access or identity.
See [development authentication](auth-dev.md).

## Threats and controls

| Threat | Implemented controls and residual risk |
| --- | --- |
| Cross-tenant access or forged identity | The authenticated principal supplies the local tenant ID; tenant-owned queries and writes check it. Entra validates signed tokens, issuer, audience and mapped tenant; dev tokens require an explicitly configured development environment and secret. `scoped_select` does not automatically secure joins or arbitrary SQL. Entra has **not been verified live**; tests use mocked tokens. |
| Excess privileges or abuse | Viewer, operator and admin permissions restrict reads, incident/investigation actions, approval decisions and audit access. Redis limits authenticated requests per tenant and user; it fails closed on Redis errors, but is skipped without Redis in development or an unset environment. It is not a pre-authentication or network-level DoS defense. Authentication and authorization events are logged or audited as applicable. |
| Prompt injection or fabricated evidence | The investigation system prompt identifies tool output as untrusted. The orchestrator uses a read-only tool allowlist, validates arguments, wraps external results as untrusted data and checks conclusion citations against collected evidence. Time, token and tool-call limits constrain work. The broader tool registry also has incident creation and approval-request tools; they are not exposed by the investigation allowlist. These measures do not guarantee that model output is correct or immune to injection; a human should review it. |
| Unauthorized or repeated changes | Operators can request changes; admins decide with a comment and cannot decide their own requests. Target ownership is checked and a preview is recorded. An approved request is atomically claimed; duplicate deliveries do not execute an already executing or terminal request. Audit records capture decisions and execution outcomes. Simulation is the only cloud adapter that implements mutations; Azure and AWS mutation methods are unsupported. |
| Secret exposure | Audit details, log messages and uncompressed JSON responses are redacted using key and text patterns. Redaction is best effort, not a guarantee against unknown formats or compressed/non-JSON responses. Avoid sending credentials in prompts, telemetry or logs, and restrict access to stored evidence. |
| Lost workers, partial execution or external side effects | Approved jobs can be re-enqueued; stale executing jobs are marked failed, not replayed, because the external outcome may be unknown. Compensation is best effort, not guaranteed rollback. Investigation steps persist, but interrupted conversations are not replayed. Reconcile external state before manual action. |

## Verification limits

- Entra integration has only been tested with mocked tokens, not against a live
  tenant. Cloud integrations are tested with mocks, not live resources.
- Automation timeout is detected **only after the adapter returns**; it does not
  hard-cancel a blocked operation.
- Adapter errors are not classified as transient. Bounded retries cover
  explicitly transient automation errors and recognized transient database
  errors, not arbitrary cloud adapter failures.
- Beat must run for periodic recovery. Recovery is not a substitute for
  backups, monitoring, operator review or checking external side effects.
