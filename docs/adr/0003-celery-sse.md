# 0003: Persist investigations and stream progress

## Decision

Queue AI investigations with Celery and Redis, persist state and steps in SQL,
and expose polling-based server-sent events. A separate synchronous incident
investigation remains available.

## Consequences

Clients can reconnect to step events using their sequence IDs. State changes can
be coalesced by polling. Duplicate task delivery is guarded; interrupted
investigations are not replayed because the provider conversation is not
persisted. Periodic recovery requires Celery beat. See
[failure recovery](../failure-recovery.md) and [API](../api.md).
