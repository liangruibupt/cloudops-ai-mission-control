# CloudOps AI Mission Control

## Local startup

Prerequisites: Docker Engine and Docker Compose. No cloud credentials are needed.

```bash
cp .env.example .env
# Add POSTGRES_PASSWORD with a unique URL-safe local development password to .env.
docker compose up --build
```

Open the web UI at http://localhost:3000 and the API at http://localhost:8000
(health check: http://localhost:8000/health; API docs: http://localhost:8000/docs).
PostgreSQL and Redis are available only inside the Compose network. The database
uses the local development password from `.env`; this setup is not for production.
Set `POSTGRES_PASSWORD` before the database volume is created. Changing it later
does not update an existing volume.
The API migrates the database and seeds it only when it is empty, so restarting
preserves existing data.
The settings template documents application environment variables; Compose
passes only the variables explicitly listed in `compose.yaml` to containers.
See [deployment](docs/deployment.md) for the topology and configuration limits.

`NEXT_PUBLIC_API_BASE_URL` is embedded in the web build; rebuild the web image
after changing it. The web app's optional `NEXT_PUBLIC_DEV_TOKEN` is sent only in Next.js
development mode, not by this Compose production build; never use a real secret
in a `NEXT_PUBLIC_` variable.

To stop the services, run `docker compose down`. To reset all database data,
including users, run `docker compose down -v`, then start again as above.

## Python development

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
`AI_PROVIDER` to `anthropic` or `foundry` to select an HTTP provider.
Anthropic requires `ANTHROPIC_API_KEY`; Foundry requires `FOUNDRY_ENDPOINT` and
`FOUNDRY_DEPLOYMENT` and uses Azure credentials, with optional
`FOUNDRY_API_KEY` fallback. See [deployment](docs/deployment.md) for keyless
Foundry configuration.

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
snapshots; execution and rechecking changes before execution are not implemented.
