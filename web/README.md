# Web frontend

Requires Node.js 24. From this directory:

```sh
npm ci
npm run dev
```

Open http://localhost:3000. The resources page calls `/api/v1/resources` on
`NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000`). Set this variable
in `.env.local` when the API is elsewhere. The API must allow the frontend's
origin for browser requests.

The explorer keeps search, provider/type/region/state filters, repeated
`tag=key:value` filters, column sorting, page, and page size in the URL so views
can be bookmarked and restored with browser navigation. Select a resource to
view its properties, tags, recent activity, and linked relationships at
`/resources/[id]`. Activity is read-only and shows the latest 20 events.

The incident list links to `/incidents/[id]`, which shows evidence, the
unconfirmed hypothesis, confidence criteria, remediation and notes. Operators
and admins can change status, add notes and run an investigation; viewers have
read-only access. On a resource page, investigation requires an existing
incident ID and a time in UTC, then opens the incident workspace. The engine
currently investigates Azure VMs.

The shell's AI investigation panel can start and monitor AI investigations;
the incident workspace also embeds the panel with the incident selected.
The AI Agent page provides the investigation workspace. Settings displays
identity and theme controls and, when enabled, local-demo session controls.
Operators and admins can start or cancel investigations, while viewers have
read-only access. Live steps and the notification center use the investigation
SSE streams. Tool evidence, citations, provider identity, and uncertainty are
shown from the API response. SSE uses the demo token as a query parameter
because browser EventSource cannot set an authorization header. URLs can be
recorded in server and proxy logs; use only short-lived local demo credentials.

The `/cost` dashboard uses the `/api/v1/cost` endpoints to show the current
month's overview and breakdowns, a 30-day spending trend, 90-day anomalies,
idle resources, and read-only recommendations. Amounts remain separated by
currency. All cost data is simulated, not actual billing; the warning remains
visible while scrolling and in loading, empty, error, and permission-denied states.

For local demos, set the frontend server environment variable
`NEXT_PUBLIC_DEMO_AUTH=true` and enter a short-lived token in the header.
The flag is read at server runtime, including in production builds; it is not a
secret. The token stays in memory unless “Keep for this tab” is selected, in
which case it is stored in sessionStorage. Clearing or replacing it closes
streams, aborts requests, and clears cached data. Never use production
credentials or put tokens or signing secrets in frontend environment variables.
An expired or rejected token is cleared, and requires a new token to be entered.

Verify the app with:

```sh
npm ci
npm run lint
npm run typecheck
npm test
npm run build
```

Run the full-stack browser tests with Python 3.12, Node.js 24 and the backend
dependencies installed:

```sh
pip install -e "..[dev]"
npm ci
npx playwright install chromium
npm run test:e2e
```

The test server migrates and seeds a temporary SQLite database, starts the
development frontend and API on ports 31742 and 31743, and uses development
authentication, the mock AI provider and simulated cloud operations. Celery
tasks run eagerly in the test server, so no external services or credentials
are required. The HTML report is written to `playwright-report/` and failed
tests retain traces in `test-results/`.

### Compose acceptance tests

These tests use the real built web image, PostgreSQL, Redis and Celery worker,
not the SQLite/eager test server. Use a disposable local Compose project and
ports 3000/8000. The suite restarts the services and writes simulated records;
it does not delete the database volume.

From the repository root, with Docker, Python 3.12 and Node.js 24:

```sh
python -m app.auth.init_dev  # creates .env once with fresh local secrets
export NEXT_PUBLIC_DEMO_AUTH=true
docker compose up -d --build
cd web
npm ci
npx playwright install --with-deps chromium
npx playwright test -c playwright.compose.config.ts
# equivalent: npm run test:e2e:compose
```

The generated `.env` must enable demo users, development auth and the mock AI
and simulated cloud providers. Do not use production credentials. Demo token
entry is opt-in at web container runtime; leave the flag unset outside a trusted
local demo. Missing Docker, a stopped stack, or an unavailable browser is
reported as BLOCKED, not a passing acceptance run. To remove the disposable
database afterwards, run `docker compose down -v` from the repository root.
For repeat starts retain `.env` and run
`NEXT_PUBLIC_DEMO_AUTH=true docker compose up -d --build` from the root;
the initializer refuses to overwrite an existing file.
