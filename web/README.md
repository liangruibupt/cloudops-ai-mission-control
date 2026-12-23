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
Operators and admins can start or cancel investigations, while viewers have
read-only access. Live steps and the notification center use the investigation
SSE streams. Tool evidence, citations, provider identity, and uncertainty are
shown from the API response. SSE uses the development token as a query
parameter because browser EventSource cannot set an authorization header; do
not use production credentials as `NEXT_PUBLIC_DEV_TOKEN`.

The `/cost` dashboard uses the `/api/v1/cost` endpoints to show the current
month's overview and breakdowns, a 30-day spending trend, 90-day anomalies,
idle resources, and read-only recommendations. Amounts remain separated by
currency. All cost data is simulated, not actual billing; the warning remains
visible while scrolling and in loading, empty, error, and permission-denied states.

For local development only, set `NEXT_PUBLIC_DEV_TOKEN` to authenticate API requests.
`NEXT_PUBLIC_` values are exposed to the browser; never use a production secret.
The token is not sent by production builds.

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
