# Web frontend

Requires Node.js 24. From this directory:

```sh
npm ci
npm run dev
```

Open http://localhost:3000. The resources page calls `/api/v1/resources` on
`NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000`). Set this variable
in `.env.local` when the API is elsewhere. The API must allow the frontend's
origin for browser requests. The resources API is not yet implemented in this
repository.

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
