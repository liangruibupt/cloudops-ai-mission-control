# CloudOps AI Mission Control

## Documentation

[Architecture](docs/architecture.md) · [ERD](docs/erd.md) ·
[API reference](docs/api.md) · [ADRs](docs/adr/0001-modular-monolith.md) ·
[Incident API](docs/incidents-api.md) · [Investigation engine](docs/investigation-engine.md) ·
[Event correlation](docs/event-correlation.md) · [Failure recovery](docs/failure-recovery.md) ·
[Dashboard](docs/dashboard.md) · [Cost intelligence](docs/cost-intelligence.md) ·
[Automation](docs/automation.md) · [Cloud identities](docs/cloud-identities.md) ·
[Development authentication](docs/auth-dev.md)

## Compose startup

Prerequisites: Docker Engine and Docker Compose. No cloud credentials are needed.

```bash
python -m app.auth.init_dev
docker compose up --build
docker compose exec api python -m app.auth.dev_token --user operator --ttl 3600
```

Open the web UI at http://localhost:3000 and the API at http://localhost:8000
(health check: http://localhost:8000/health; API docs: http://localhost:8000/docs).
PostgreSQL and Redis are available only inside the Compose network. The database
uses the local development password from `.env`; this setup is not for production.
Set `POSTGRES_PASSWORD` before the database volume is created. Changing it later
does not update an existing volume.
The initializer migrates the database and seeds simulation data only when it is
empty, so restarting preserves existing data. The helper creates a private
`.env` with random local secrets and enables idempotent demo-user seeding.
The settings template documents application environment variables; Compose
passes only the variables explicitly listed in `compose.yaml` to containers.
See [deployment](docs/deployment.md) for the topology and configuration limits.

The API and worker use the same PostgreSQL database. The token CLI supports the
seeded demo users described in [development authentication](docs/auth-dev.md).
The Compose web production build does not send development tokens, so use an
API client for authenticated requests. See [architecture](docs/architecture.md)
and the API-only local demo below.

`NEXT_PUBLIC_API_BASE_URL` is embedded in the web build; rebuild the web image
after changing it. The web app's optional `NEXT_PUBLIC_DEV_TOKEN` is sent only in Next.js
development mode, not by this Compose production build; never use a real secret
in a `NEXT_PUBLIC_` variable.

To stop the services, run `docker compose down`. To reset all database data,
including users, run `docker compose down -v`, then start again as above.

## Local development

Requires Python 3.12 or newer.

```bash
# Install
pip install -e ".[dev]"

# Initialize or upgrade the database (set DATABASE_URL to use PostgreSQL)
alembic upgrade head

# Seed synthetic data (uses DATABASE_URL; upgrades the database schema)
python -m app.simulation seed --seed 42
# To replace an existing dataset, add --reset: this deletes ALL application data, including users.

# Run
uvicorn app.main:app --reload

# Lint
ruff check .

# Test
python -m pytest -q
```

The default database is `sqlite:///./cloudops.db`. The seed command requires an
empty database unless `--if-empty` or `--reset` is supplied.

In another terminal, with Node.js 24:

```bash
cd web
npm ci
npm run dev
# Separate verification commands:
npm run lint
npm run typecheck
npm test
npm run build
```

The UI is at http://localhost:3000; the local API is at
http://localhost:8000, with interactive documentation at
http://localhost:8000/docs and schema at http://localhost:8000/openapi.json.
The web development server can use `NEXT_PUBLIC_DEV_TOKEN`. For browser
requests, configure `CORS_ALLOWED_ORIGINS` as a JSON array of trusted origins
in the API environment, or use a same-origin proxy.

### API demo walkthrough

After installing, migrating and seeding an **empty local SQLite database** as
above, use the same shell for these development-only commands. They create an
operator in synthetic tenant 1 and mint a one-hour token; do not use or publish
this token outside local development.

```bash
export APP_ENV=development AUTH_MODE=dev
export DEV_AUTH_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export NEXT_PUBLIC_DEV_TOKEN="$(python - <<'PY'
from app.auth.dev import mint_dev_token
from app.persistence.models import Role, User
from app.persistence.session import SessionLocal

with SessionLocal() as session:
    user = User(tenant_id=1, role=Role.operator)
    session.add(user)
    session.commit()
    print(mint_dev_token(user.id))
PY
)"
uvicorn app.main:app --host 127.0.0.1 --port 8000 &
API_PID=$!
python - <<'PY'
import os
import time
import httpx

for attempt in range(30):
    try:
        httpx.get("http://127.0.0.1:8000/health").raise_for_status()
        break
    except httpx.HTTPError:
        if attempt == 29:
            raise
        time.sleep(1)
headers = {"Authorization": "Bearer " + os.environ["NEXT_PUBLIC_DEV_TOKEN"]}
for path in ("/api/v1/me", "/api/v1/resources", "/api/v1/incidents", "/api/v1/cost/overview"):
    response = httpx.get("http://127.0.0.1:8000" + path, headers=headers)
    response.raise_for_status()
    print(path, response.json())
PY
kill "$API_PID"
unset NEXT_PUBLIC_DEV_TOKEN DEV_AUTH_SECRET
```

Explore incident details and the synchronous investigation in the
[API reference](docs/api.md). Queued investigations and approved automation
also require a running Redis and a worker sharing the API's `DATABASE_URL` and
provider settings. With `DATABASE_URL` and `REDIS_URL` set identically in the
API and worker environments, start these in separate terminals:

```bash
celery -A app.workflows.celery_app:celery_app worker --loglevel=info
celery -A app.workflows.celery_app:celery_app beat --loglevel=info
```

Beat enables periodic recovery; see [failure recovery](docs/failure-recovery.md).
Real-cloud and real-AI calls are not part of this synthetic demo.

### Verification status

For this documentation update, `pip install -e ".[dev]"`, `ruff check .`,
`python -m pytest -q`, and all five web install/lint/typecheck/test/build
commands above were run. Migration and seed were run with `DATABASE_URL`
pointing to a temporary SQLite database; the API walkthrough was exercised
against that database on a different local port. The Next development server
was started on a different port. Compose was built and started using an isolated
project name and environment-supplied local password; health and web URLs
returned 200 and the isolated stack and volume were removed. The literal
`cp .env.example .env`, interactive edit, default-project `docker compose down`,
and destructive `--reset` commands were not run. Authenticated browser,
queued-worker, Celery beat, external provider and Entra flows were not verified
end to end; the standalone worker and beat commands above were not run.

## Authentication and governance

Development tokens require `AUTH_MODE=dev`, `APP_ENV=development`, and a configured
`DEV_AUTH_SECRET`. Development authentication is refused in production.
For Entra authentication set `AUTH_MODE=entra`, `ENTRA_ISSUER`, `ENTRA_AUDIENCE`,
`ENTRA_JWKS_URL`, and `ENTRA_TENANT_MAP` (a JSON object mapping Entra tenant IDs
to distinct existing local tenant IDs). Configure the three app-role claim names with
`ENTRA_READER_ROLE`, `ENTRA_CLOUD_ADMIN_ROLE`, and `ENTRA_APPROVAL_ADMIN_ROLE` if
the default CloudOps app roles differ. Users are provisioned on first valid login;
roles are refreshed on subsequent requests, and a user with no recognized role is
disabled until a token with a recognized role is presented.

### Entra ID setup

**Not verified live — no Entra tenant available; validated with mocked tokens only.**

1. In Microsoft Entra ID, register an application for this API. Under **Expose an API**,
   configure its Application ID URI and expose a delegated scope. Configure access
   tokens as version 2 and authorize a client to request that scope.
2. Under **App roles**, create user/group roles with values `CloudOps.Reader`
   (viewer), `CloudOps.CloudAdmin` (operator), and `CloudOps.ApprovalAdmin`
   (admin). In **Enterprise applications**, assign the appropriate users or groups
   to these roles. Tokens without a recognized app role are rejected.
3. Use your tenant's v2 OpenID Connect discovery document to obtain the exact
   `issuer` and `jwks_uri` values, and set them as `ENTRA_ISSUER` and
   `ENTRA_JWKS_URL`. Set `ENTRA_AUDIENCE` to the API's application (client) ID
   for v2 access tokens. The API validates RS256 access tokens, issuer, audience,
   expiry, and not-before time.
4. Create local tenant records and set `ENTRA_TENANT_MAP` to a JSON object mapping
   each Entra `tid` claim to a distinct existing local tenant ID, for example
   `{"<entra-tenant-id>": 1}`. Unknown tenant IDs are rejected.
5. Set `AUTH_MODE=entra`, configure `REDIS_URL`, and restart the API. Clients
   must request an access token for the API and send it using the HTTP authorization
   header using the standard OAuth 2.0 access-token scheme. When Entra settings are unset,
   the default remains `AUTH_MODE=dev`; dev tokens require
   an explicitly development environment and are not permitted in production.

Set `REDIS_URL` for the per-user, per-tenant limiter; it fails closed outside development
when Redis is unavailable. `RATE_LIMIT` and `RATE_LIMIT_WINDOW` configure the limit
and window in seconds. Administrators can query `/api/audit-logs` using `event_type`,
`actor`, `start`, `end`, `page`, and `page_size` filters. Credentials must not be
included in free-form input or log messages; redaction is defense in depth.

The seed includes 90 days of simulated costs with spikes and idle compute metrics.
`GET /api/v1/resources/{id}/relationships` returns tenant-scoped related resources
as a list of `{relationship_type, resource}` objects; all authenticated roles can
read it.

## Investigation events

`GET /api/investigations/{id}/events` streams SSE `status`, `step`, and `terminal`
events, closing after the terminal event. Step events contain sequence, kind, and
tool name only; their SSE IDs are step sequence numbers. Reconnect with the
`Last-Event-ID` header to receive later steps; status and terminal snapshots are
sent again. `GET /api/investigations/events` streams tenant-wide `status` snapshots,
including completed and failed investigations. It remains open and sends current
states on connection; it does not provide durable event history. Both streams
send heartbeat comments and poll at `INVESTIGATION_SSE_POLL_INTERVAL` seconds
(default 1). Polling can coalesce intermediate status or progress changes.

Pass the existing development credential using the `Authorization` header. Native browser
`EventSource` clients may instead pass the same token as `?token=...` on these
two endpoints only. URLs can be recorded in access logs and browser history, so
use short-lived dev tokens, HTTPS, and avoid logging query strings.

## Provider interfaces

`app.cloud.get_cloud_adapter(provider, session, tenant_id)` defaults to a
database-backed simulation scoped to the tenant and the `azure` or `aws`
provider. Set `CLOUD_PROVIDER=azure` with `AZURE_SUBSCRIPTION_ID`, or
`CLOUD_PROVIDER=aws` with `AWS_REGION`, to select a keyless SDK adapter. Azure
uses `DefaultAzureCredential`; AWS uses the boto3 default credential chain. No
cloud keys belong in application settings. Activity and metric queries accept
optional resource and inclusive time filters; activity also supports correlation
ID, caller and operation, and metrics support metric name. Use `None` for the
provider to query both simulated clouds. See [cloud identity setup](docs/cloud-identities.md)
for least-privilege read and approved-automation roles.

Authenticated users can query `GET /api/v1/activity-logs` and `GET /api/v1/metrics`.
Both accept `resource_id`, `start`, `end`, `cloud`, `page`, and `page_size`.
Activity logs additionally accept `correlation_id`, `caller`, and `operation`;
metrics accept `metric_name`. Responses contain `items`, `total`, `page`, and
`page_size`, ordered by timestamp and ID. Time bounds are inclusive. The
tenant-scoped functions in `app.cloud.queries` expose the same queries to services.

`app.ai.get_ai_provider(settings)` defaults to the deterministic mock. Set
`AI_PROVIDER` to `anthropic` or `foundry` to make real provider calls.
Anthropic requires `ANTHROPIC_API_KEY`; Foundry requires `FOUNDRY_ENDPOINT`
and `FOUNDRY_DEPLOYMENT`, using `DefaultAzureCredential` with optional
`FOUNDRY_API_KEY` fallback. See [AI providers](docs/adr/0002-ai-providers.md)
and [deployment](docs/deployment.md) for keyless Foundry configuration.

## Agent tools

`app.ai.tools.TOOLS` maps tool names to definitions with `execute(context, arguments)`.
Construct `ToolContext` with an authenticated `Principal` and a database session;
never construct the principal from model-supplied arguments. `get_tool_definitions()`
returns Anthropic-format schemas. Each tool checks the principal's role and tenant,
returns JSON-compatible data or an `error` with a code and message, and treats
stored content as untrusted. Reports and remediation use stored evidence and
recommendations; missing recommendations are reported rather than invented.

The approval tool accepts a structured `operation`, `target_resource_id` where
applicable, and operation-specific `params`. It creates a pending approval with
a change preview; it does not execute the operation.

The same input is accepted by `POST /api/approvals`; for example,
`{"operation":"stop_vm","target_resource_id":1}` or
`{"operation":"add_tag","target_resource_id":1,"params":{"key":"team","value":"ops"}}`.
`create_incident` takes the incident creation fields in `params`, and
`generate_report` takes `{"incident_id":1}`. Requests expire after 24 hours by
default; `expires_at` can specify another future time. List or inspect requests
at `GET /api/approvals` (optional `status` filter) and `GET /api/approvals/{id}`.
An approval administrator other than the requester decides with a nonempty
`comment` at `POST /api/approvals/{id}/approve` or `/reject`. Previews are
snapshots; approval queues execution. See [automation](docs/automation.md) for
execution, idempotency, recovery and provider limitations.
