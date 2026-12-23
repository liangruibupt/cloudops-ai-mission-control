# CloudOps AI Mission Control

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

## Provider interfaces

`app.cloud.get_cloud_adapter(provider, session, tenant_id)` returns a database-backed
simulation scoped to the tenant and the `azure` or `aws` provider. Activity and
metric queries accept optional resource and inclusive time filters. The Azure and
AWS interfaces are reserved for future integrations.

`app.ai.get_ai_provider(settings)` defaults to the deterministic mock. Set
`AI_PROVIDER` to `anthropic` or `foundry` to select a configuration-only stub.
Anthropic requires `ANTHROPIC_API_KEY`; Foundry requires `FOUNDRY_ENDPOINT`,
`FOUNDRY_API_KEY`, and `FOUNDRY_DEPLOYMENT`. Configured stubs do not make network
calls and raise `NotImplementedError` until a real integration is added.
