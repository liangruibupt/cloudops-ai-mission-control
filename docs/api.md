# API reference

This inventory is derived from `app.main.app.openapi()`; `/docs` and
`/openapi.json` on the running API provide the complete schemas, parameters
and validation rules. Paths below use the parameter names in that schema.
They exclude FastAPI's documentation endpoints, which are not OpenAPI operations.

Except for health and version, requests require authentication. Follow the
header instructions in [development authentication](auth-dev.md). Roles are
viewer, operator and admin; each listed role also includes higher roles. Reads
and writes are tenant-scoped. Missing/invalid credentials return 401,
insufficient permissions 403, missing or cross-tenant objects 404, and invalid
input generally 422. Some conflicts return 409 and broker failures 503.
See [development authentication](auth-dev.md) and [tenancy](adr/0005-tenancy.md).

## Operations

| Method | Path | Minimum role | Purpose |
| --- | --- | --- | --- |
| GET | `/health` | public | Health |
| GET | `/version` | public | Package version |
| GET | `/api/v1/me` | viewer | Current principal |
| GET | `/api/audit-logs` | admin | Filtered, paginated audit log |
| POST | `/api/approvals` | operator | Request action |
| GET | `/api/approvals` | viewer | List requests |
| GET | `/api/approvals/{request_id}` | viewer | Request detail |
| POST | `/api/approvals/{request_id}/approve` | admin | Approve and enqueue |
| POST | `/api/approvals/{request_id}/reject` | admin | Reject |
| GET | `/api/automation/executions` | operator | List executions |
| GET | `/api/automation/executions/{execution_id}` | operator | Execution detail |
| GET | `/api/v1/cost/overview` | viewer | Cost totals |
| GET | `/api/v1/cost/by-provider` | viewer | Cost by provider |
| GET | `/api/v1/cost/by-group` | viewer | Cost by resource group |
| GET | `/api/v1/cost/trends` | viewer | Cost trends |
| GET | `/api/v1/cost/anomalies` | viewer | Cost anomalies |
| GET | `/api/v1/cost/idle-resources` | viewer | Idle resources |
| GET | `/api/v1/cost/recommendations` | viewer | Recommendations |
| GET | `/api/investigations` | viewer | List queued investigations |
| POST | `/api/investigations` | operator | Start queued investigation |
| GET | `/api/investigations/events` | viewer | Tenant-wide SSE snapshots |
| GET | `/api/investigations/{investigation_id}/events` | viewer | Investigation SSE |
| GET | `/api/investigations/{investigation_id}` | viewer | Investigation and steps |
| POST | `/api/investigations/{investigation_id}/cancel` | operator | Request cancellation |
| GET | `/api/v1/dashboard/summary` | viewer | Dashboard summary |
| GET | `/api/v1/dashboard/timeseries` | viewer | Dashboard metrics |
| GET | `/api/v1/incidents` | viewer | List incidents |
| POST | `/api/v1/incidents` | operator | Create incident |
| GET | `/api/v1/incidents/{incident_id}` | viewer | Incident detail |
| POST | `/api/v1/incidents/{incident_id}/notes` | operator | Add note |
| PATCH | `/api/v1/incidents/{incident_id}/status` | operator | Change status |
| POST | `/api/v1/incidents/{incident_id}/investigate` | operator | Synchronous VM investigation |
| GET | `/api/v1/resources` | viewer | List resources |
| GET | `/api/v1/resources/{resource_id}` | viewer | Resource detail |
| GET | `/api/v1/resources/{resource_id}/activity` | viewer | Resource activity |
| GET | `/api/v1/resources/{resource_id}/relationships` | viewer | Related resources |
| GET | `/api/v1/activity-logs` | viewer | Activity log page |
| GET | `/api/v1/metrics` | viewer | Metric sample page |

## Examples

These are illustrative; IDs must belong to the authenticated tenant. Responses
marked “excerpt” omit fields. Supply your credential in the Authorization
header without committing it. For example:

```http
GET /api/v1/me HTTP/1.1
```

```json
{"user_id": 1, "tenant_id": 1, "role": "operator"}
```

`GET /health` responds `{"status":"ok"}`. For a paginated read,
`GET /api/v1/incidents?page=1&page_size=20` returns an object with `items`,
`total`, `page` and `page_size`. Dashboard, resource, telemetry and cost
filters and response semantics are described in [dashboard](dashboard.md),
[cost intelligence](cost-intelligence.md), and the live schema.

Create an incident with `POST /api/v1/incidents` (201):

```json
{"severity":"high","status":"open","detected_at":"2026-01-01T00:00:00Z","summary":"VM stopped","resource_ids":[1],"synthetic":true}
```

Response excerpt: `{"id":1,"severity":"high","status":"open","summary":"VM stopped","synthetic":true}`.
Add a note with `POST /api/v1/incidents/1/notes` and `{"text":"Checking activity"}`;
the 201 response includes `id`, `author`, `timestamp` and `text`. Change state
with `PATCH /api/v1/incidents/1/status` and `{"status":"resolved"}`; the 200
response is the updated incident. For the synchronous investigation use
`POST /api/v1/incidents/1/investigate` with
`{"resource_id":1,"when":"2026-01-01T00:00:00Z"}`; the 200 response contains
the timeline, evidence gaps and hypothesis. See [incident API](incidents-api.md).

Start a queued investigation with `POST /api/investigations` (202):

```json
{"question":"Why did the VM stop?","incident_id":1}
```

Response excerpt: `{"id":1,"question":"Why did the VM stop?","status":"queued","progress":0,"provider":"mock","is_mock":true}`.
`POST /api/investigations/1/cancel` has no body and returns the investigation,
possibly with cancellation pending. Connect to its events using the same
authorization header. A stream might contain:

```text
event: status
data: {"investigation_id": 1, "status": "running", "progress": 10}

id: 1
event: step
data: {"sequence": 1, "kind": "tool", "tool_name": "get_resource"}
```

Per-investigation streams send status, step and terminal events and close on
terminal state. Reconnect with `Last-Event-ID` to resume later steps. The
tenant stream sends status snapshots and remains open; both send heartbeats.
For browser `EventSource` only, these two endpoints also accept `?token=...`;
URLs can leak into logs and history. Polling can coalesce state changes.

Request an action with `POST /api/approvals` (201):

```json
{"operation":"add_tag","target_resource_id":1,"params":{"key":"team","value":"ops"}}
```

Response excerpt: `{"id":1,"operation":"add_tag","status":"pending","target_resource_id":1}`.
An admin other than the requester uses `POST /api/approvals/1/approve` or
`/reject`, with `{"comment":"Reviewed"}`; the 200 response is the updated
request. Approval queues execution; it does not guarantee success. See
[automation](automation.md) for idempotency, recovery and provider limits.

## Coverage check

From the repository root, compare the documented method/path pairs to the
running app's schema (the check rejects missing and extra pairs):

```bash
python - <<'PY'
import re
from pathlib import Path
from app.main import app

documented = set(re.findall(r"\| (GET|POST|PATCH|PUT|DELETE) \| `([^`]+)` \|", Path("docs/api.md").read_text()))
actual = {(method.upper(), path) for path, operations in app.openapi()["paths"].items() for method in operations}
print("missing:", actual - documented, "extra:", documented - actual)
assert actual == documented
PY
```

Return to [architecture](architecture.md) or the [README](../README.md).
