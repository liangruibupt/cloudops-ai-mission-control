# CloudOps AI Mission Control

## Local startup

Prerequisites: Docker Engine and Docker Compose. No cloud credentials are needed.

```bash
cp .env.example .env
# Edit .env and change POSTGRES_PASSWORD to a URL-safe local development password.
docker compose up --build
```

Open the web UI at http://localhost:3000 and the API at http://localhost:8000
(health check: http://localhost:8000/health; API docs: http://localhost:8000/docs).
PostgreSQL and Redis are available only inside the Compose network. The database
uses the local development password from `.env`; this setup is not for production.
Set `POSTGRES_PASSWORD` before the database volume is created. Changing it later
does not update an existing volume.
The API migrates the database and seeds it only when it is empty, so restarting
preserves existing data.

`NEXT_PUBLIC_API_BASE_URL` is embedded in the web build; rebuild the web image
after changing it. The API does not yet implement authentication or the resources
endpoint. The web app's optional `NEXT_PUBLIC_DEV_TOKEN` is sent only in Next.js
development mode, not by this Compose production build; never use a real secret
in a `NEXT_PUBLIC_` variable.

To stop the services, run `docker compose down`. To reset all database data,
including users, run `docker compose down -v`, then start again as above.

## Python development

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
