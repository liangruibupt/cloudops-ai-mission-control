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
