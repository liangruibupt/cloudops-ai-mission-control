# Deployment guide

The supplied Compose stack is for local development, not a hardened production
deployment. The application settings and defaults are in
[`app/core/config.py`](../app/core/config.py); [`.env.example`](../.env.example)
lists every settings variable. Optional entries are commented out to keep them
unset. `Settings` reads the process environment; copying a file does not
automatically load it into the application process.

## Topology

| Component | Purpose and deployment considerations |
| --- | --- |
| Web | Next.js browser UI. `NEXT_PUBLIC_API_BASE_URL` is a web **build-time** input; rebuild the image when it changes. |
| API | FastAPI authenticates and authorizes requests, accesses the database and queues work. The container runs as a non-root user. Run migrations before serving traffic. |
| Worker | Celery executes investigations, automation and recovery jobs. Configure the same database, Redis, authentication and provider settings as needed by its jobs. |
| Beat | Run one Celery beat scheduler, e.g. `celery -A app.workflows.celery_app:celery_app beat --loglevel=info`, with the same broker settings. It schedules recovery every minute. Compose does **not** define beat. |
| Postgres | Persistent application, evidence, approval and audit data. Back up, test restoration, and limit access. |
| Redis | Celery broker and authenticated request rate limits. Restrict access and protect transport and credentials appropriate to the deployment. |

Compose starts Postgres, Redis, API, worker and web; the API runs migrations
and seeds simulation data on startup. It binds web and API to localhost.
It is not a production manifest: notably the worker receives only `REDIS_URL`,
not the API's `DATABASE_URL`, and no beat service is provided. Production
orchestration must supply a shared Postgres URL to API and worker, configure
the other needed settings for each process, and operate beat separately.
Do not expose development authentication or the unprotected local Redis setup
to untrusted networks.

For local Compose startup, the Compose-only `POSTGRES_PASSWORD` is required;
it is not a `Settings` variable and therefore is not in `.env.example`.
Supply a unique URL-safe local password securely in the shell or an untracked
Compose `.env` file, then run `docker compose up --build`. Compose also accepts
the optional web build input `NEXT_PUBLIC_API_BASE_URL` (default
`http://localhost:8000`). Neither input is automatically propagated as an
application setting. See [README](../README.md) for the local workflow.

## Configuration and identity

No `Settings` field is unconditionally required: defaults use SQLite,
simulation and the mock AI provider, and development authentication is disabled
unless both `APP_ENV=development` (or `dev`) and a unique `DEV_AUTH_SECRET`
are supplied. For a shared deployment set `DATABASE_URL`, `REDIS_URL`, a
non-development `APP_ENV`, and the appropriate auth and provider settings
below in each relevant process. Store secrets in a managed secret store, not
in the template, image or source control. Configure TLS at the ingress and
for service connections, least-privilege database access, backups, monitoring,
and network isolation; the sample stack does not provide these controls.

- **Entra:** set `AUTH_MODE=entra`, `ENTRA_ISSUER`, `ENTRA_AUDIENCE`,
  `ENTRA_JWKS_URL`, and `ENTRA_TENANT_MAP` (a JSON object mapping distinct
  external tenant IDs to existing positive local tenant IDs). Configure
  `ENTRA_READER_ROLE`, `ENTRA_CLOUD_ADMIN_ROLE` and
  `ENTRA_APPROVAL_ADMIN_ROLE` if the defaults differ from app roles. Verify
  issuer, audience, role assignments and provisioning in your environment;
  live Entra has not been verified by this project.
- **Azure:** set `CLOUD_PROVIDER=azure` and `AZURE_SUBSCRIPTION_ID`; use a
  managed identity via `DefaultAzureCredential`. Grant only Reader and
  Monitoring Reader at the narrowest necessary scope. See
  [cloud identities](cloud-identities.md) for suggested roles; Azure cloud
  mutation methods are currently unsupported.
- **AWS:** set `CLOUD_PROVIDER=aws` and `AWS_REGION`; use an attached IAM
  workload role through boto3's default credential chain. Restrict read
  permissions and scope as described in [cloud identities](cloud-identities.md).
  AWS cloud mutation methods are currently unsupported.
- **Foundry:** set `AI_PROVIDER=foundry`, `FOUNDRY_ENDPOINT` and
  `FOUNDRY_DEPLOYMENT`. Use managed identity with inference permission limited
  to the required Foundry resource/deployment, using
  `DefaultAzureCredential` for the Cognitive Services scope. Leave
  `FOUNDRY_API_KEY` unset for keyless use; the implementation can fall back to
  it if credential acquisition fails. Validate the role and model endpoint in
  the target environment.
- **Anthropic:** if selected instead, set `AI_PROVIDER=anthropic` and supply
  `ANTHROPIC_API_KEY` securely; `ANTHROPIC_MODEL` selects the model. This
  provider is not keyless.

`RATE_LIMIT` and `RATE_LIMIT_WINDOW` configure the per-user window;
`AGENT_MAX_SECONDS`, `AGENT_MAX_TOOL_CALLS` and `AGENT_MAX_TOKENS` bound
investigation work; `INVESTIGATION_SSE_POLL_INTERVAL` controls event polling.
Review defaults and capacity before deployment. Cloud integrations are tested
with mocks; neither live Entra nor live cloud provisioning is verified here.
See [threat model](threat-model.md) for timeout, retry and recovery limits.
