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

Compose starts Postgres, Redis, a one-shot initializer, API, worker and web.
The initializer completes migrations and simulation seeding before the API
and worker start; both share the same database, Redis, auth and provider
settings. It binds web and API to localhost. Compose does not provide beat.
Production orchestration must configure each process and operate beat separately.
Do not expose development authentication or the unprotected local Redis setup
to untrusted networks.

For local Compose startup, run these commands from the repository root:

```sh
python -m app.auth.init_dev
NEXT_PUBLIC_DEMO_AUTH=true docker compose up -d --build
docker compose exec api python -m app.auth.dev_token --user operator --ttl 3600
```

On repeat starts, keep `.env` and run
`NEXT_PUBLIC_DEMO_AUTH=true docker compose up -d --build` without rerunning the
initializer. `docker compose down` stops the stack; `docker compose down -v`
also deletes the database volume. The runtime flag enables token entry only for
the trusted local demo; see [development auth](auth-dev.md).

The helper creates a private, git-ignored `.env` with random PostgreSQL and
development signing secrets and opts into demo-user seeding. It refuses to
overwrite an existing `.env`; keep this file and minted tokens private. To opt
out, set `DEMO_SEED_USERS=false` before starting. The users are added only in
development with dev auth, and only to the two synthetic tenants. Existing
users are not modified; reruns do not duplicate them. This is not a production
bootstrap mechanism. See [development auth](auth-dev.md) for user roles.

Compose also accepts
the optional web build input `NEXT_PUBLIC_API_BASE_URL` (default
`http://localhost:8000`). Keep secrets and tokens out of frontend source, images,
build arguments and all `NEXT_PUBLIC_*` variables; supply server secrets at runtime.
The Compose CORS allowlist is exactly `http://localhost:3000` and
`http://127.0.0.1:3000`. Outside Compose, configure `CORS_ALLOWED_ORIGINS` as a
JSON array of trusted origins; it defaults to empty and wildcards are rejected.
CORS is a browser-origin policy, not authentication or network access control.
See [README](../README.md) for the local workflow.

## Configuration and identity

No `Settings` field is unconditionally required: defaults use SQLite,
simulation and the mock AI provider, and development authentication is disabled
unless both `APP_ENV=development` (or `dev`) and a unique `DEV_AUTH_SECRET`
are supplied. For a shared deployment set `DATABASE_URL`, `REDIS_URL`, a
`APP_ENV=production`, `AUTH_MODE=entra`, and appropriate provider settings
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
