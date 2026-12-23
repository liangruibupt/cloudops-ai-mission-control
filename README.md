# CloudOps AI Mission Control

Requires Python 3.12 or newer.

```bash
# Install
pip install -e ".[dev]"

# Initialize or upgrade the database (set DATABASE_URL to use PostgreSQL)
alembic upgrade head

# Run
uvicorn app.main:app --reload

# Lint
ruff check .

# Test
python -m pytest -q
```
