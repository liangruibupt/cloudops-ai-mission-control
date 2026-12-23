# Investigation failure recovery

Investigation steps and their evidence references are committed individually. The
conversation needed to resume a provider safely is not persisted, so interrupted
investigations are **not** replayed. Start a new investigation if needed; the
original steps remain available.

| Failure | Behaviour |
| --- | --- |
| AI provider timeout | The investigation becomes `timed_out`; committed steps remain available. |
| Cloud API throttling | A read-only tool raising HTTP 429 is retried up to three attempts with 1 and 2 second backoffs. If exhausted, the investigation can complete with that tool's evidence marked unavailable. |
| Partial tool failure | Other tools and the provider may continue. A completed result records the failed tool in `missing_evidence`, even if the provider omits it. |
| Database connection interruption | Invalidated connections, SQLSTATE connection errors, serialization failures and deadlocks are retried up to three attempts with backoff. Step writes are transactional and recognize an already committed step after an ambiguous commit. Exhausted retries fail the run where possible; committed evidence remains. |
| Worker crash | A stale `running` investigation becomes `interrupted` with an error and finish time. Committed steps remain; no automatic replay occurs. |

Workers reconcile at startup. Run Celery beat with the same application to enqueue
reconciliation every minute, including when a crash occurs after startup or before
the heartbeat becomes stale. A heartbeat older than ten minutes is stale; missing
heartbeats fall back to the start or creation time. The threshold exceeds the
330-second task hard limit. Keep it greater than the hard limit if deployment
settings are changed, and keep the Redis visibility timeout (900 seconds) greater
than the hard limit. Task acknowledgment is late and worker loss requests
redelivery. Only `queued` investigations can be claimed, so duplicate deliveries
cannot rerun a `running` or terminal investigation. Reconciliation and step
writes are conditional and transactional: a late worker cannot append after
the run has been interrupted. Cancellation and terminal runs are not restarted.

The fault injections in `tests/test_failure_recovery.py` are test-only and need
neither cloud credentials nor Redis.
