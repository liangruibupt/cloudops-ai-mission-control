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

The CLI only works with development dev authentication and looks up an existing,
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

Protected routes should depend on `get_principal` or `require_role(Role.operator)`
(roles are ordered viewer, operator, admin). `get_tenant_context` returns the
authenticated tenant ID. Use `scoped_select(Model, principal)` for reads of
tenant-owned models, and enforce tenant ownership separately for writes and
other queries. This helper does not automatically scope joins or arbitrary SQL.
