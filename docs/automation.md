# Automation execution

Only an approved request can be claimed by the automation worker. The approval
transition commits before Celery enqueueing. If enqueueing fails, the API
records an audit event and leaves the request approved; the periodic recovery
task re-enqueues requests that remain approved.

The worker atomically changes `approved` to `executing` and records an attempt
before performing an operation. Duplicate deliveries use the same
approval-and-operation idempotency key and do not claim or execute a request
that is already executing or terminal. Transient failures are retried with
bounded exponential backoff. A stale `executing` request is marked failed and
audited, but is not replayed: after worker loss, the system cannot know whether
an external operation took effect before the worker stopped.

The simulation adapter is the only provider that mutates resources. Azure and
AWS mutation methods remain unsupported until their provider work is
implemented. Where possible, failed operations attempt compensation, such as
restoring a tag or reversing a known VM power-state change. Compensation is
not a guaranteed rollback; it may itself fail, and external side effects may
not be reversible.
