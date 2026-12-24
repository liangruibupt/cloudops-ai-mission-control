# Development authentication

This is a mock authentication mechanism for local development and tests only.
It is not a production identity provider. It is disabled unless `APP_ENV` is
explicitly `dev` or `development` and `DEV_AUTH_SECRET` is set. Use a strong,
unique secret supplied through the environment; never commit it. Changing the
secret invalidates existing tokens.

For the local Compose demo, follow the initialization steps in the
[deployment guide](deployment.md). The opt-in demo users are `viewer`,
`operator`, `requester`, `approval-admin`, and `tenant2`. The requester and
operator have the operator role, the approval-admin has the admin role, and
tenant2 is a viewer in the second synthetic tenant. Mint a token inside the
API container:

```sh
docker compose exec api python -m app.auth.dev_token --user operator --ttl 3600
```

The CLI only works with development authentication and looks up an existing,
enabled demo user. Alternatively, create a tenant and user and mint a token for
the user's ID in a Python shell using the application environment:

```python
from app.auth.dev import mint_dev_token

token = mint_dev_token(user_id=1)  # expires in one hour by default
```

Send it to `GET /api/v1/me` in the Authorization header using the `Bearer`
authentication scheme. The optional
`expires_in` argument is in seconds and is limited to 24 hours. Treat tokens as
credentials. The server reads the user's current tenant and role from the
database for each request; deleting the user invalidates their tokens.

For the Compose browser demo, start web with `NEXT_PUBLIC_DEMO_AUTH=true` as
shown in [deployment](deployment.md). In Settings, paste a token into
**Local-demo session** and select **Start session**. The displayed expiry is
informational; the API verifies the token. Tokens default to one hour and
`--ttl` accepts seconds up to 24 hours. An expired or rejected token is cleared;
mint and enter a new one. **Switch identity** clears the current session before
entering another user's token; **Logout** clears it. Clearing or replacing a
token aborts requests, closes streams and clears cached data. Tokens are held
in memory by default; the header's optional “Keep for this tab” uses
sessionStorage. Browser event streams may place the token in a URL that can
appear in logs. Use short-lived local tokens only, never real credentials.

Protected routes should depend on `get_principal` or `require_role(Role.operator)`
(roles are ordered viewer, operator, admin). `get_tenant_context` returns the
authenticated tenant ID. Use `scoped_select(Model, principal)` for reads of
tenant-owned models, and enforce tenant ownership separately for writes and
other queries. This helper does not automatically scope joins or arbitrary SQL.
