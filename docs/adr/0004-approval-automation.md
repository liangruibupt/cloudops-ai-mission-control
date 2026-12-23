# 0004: Gate automation on approval and idempotent claims

## Decision

An operator requests an action with a preview. An admin other than the requester
approves or rejects it with a comment. Approval commits before enqueueing;
the worker claims approved requests atomically and records execution attempts
and an idempotency key.

## Consequences

Duplicate delivery does not re-execute claimed or terminal requests. A stale
execution fails rather than being blindly replayed because external effects
may already have happened. Compensation is best effort, not a transaction
across cloud services. Only the simulation adapter currently mutates resources.
See [automation](../automation.md) and [API](../api.md).
