# Development authentication

This is a mock authentication mechanism for local development and tests only.
It is not a production identity provider. It is disabled unless `APP_ENV` is
explicitly `dev` or `development` and `DEV_AUTH_SECRET` is set. Use a strong,
unique secret supplied through the environment; never commit it. Changing the
secret invalidates existing tokens.

Create a tenant and user in the database, then mint a token for the user's ID
in a Python shell using the same environment as the application:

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
