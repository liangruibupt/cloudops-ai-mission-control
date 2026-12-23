import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
from pathlib import Path

state = Path(os.environ["CLOUDOPS_E2E_DIR"])
state.mkdir(mode=0o700)
os.environ.update(
    DATABASE_URL=f"sqlite:///{state / 'e2e.db'}",
    APP_ENV="dev",
    DEV_AUTH_SECRET=secrets.token_urlsafe(32),
    AUTH_MODE="dev",
    AI_PROVIDER="mock",
    CLOUD_PROVIDER="simulation",
    RATE_LIMIT="10000",
)

import uvicorn
from fastapi.middleware.cors import CORSMiddleware

from app.auth.dev import mint_dev_token
from app.main import app
from app.persistence.models import Role, User
from app.persistence.session import SessionLocal
from app.simulation.__main__ import seed_database
from app.workflows.celery_app import celery_app

seed_database(42)
with SessionLocal() as session:
    session.add_all([
        User(id=1, tenant_id=1, role=Role.admin),
        User(id=2, tenant_id=1, role=Role.operator),
        User(id=3, tenant_id=1, role=Role.viewer),
    ])
    session.commit()

tokens = {name: mint_dev_token(user_id, expires_in=86400) for name, user_id in
          (("admin", 1), ("operator", 2), ("viewer", 3))}
(state / "tokens.json").write_text(json.dumps(tokens))
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:31742"],
    allow_methods=["*"],
    allow_headers=["*"],
)
celery_app.conf.task_always_eager = True
celery_app.conf.task_eager_propagates = True

web_env = {
    **os.environ,
    "NEXT_PUBLIC_API_BASE_URL": "http://127.0.0.1:31743",
    "NEXT_PUBLIC_DEV_TOKEN": tokens["admin"],
}
web = subprocess.Popen(["npm", "run", "dev", "--", "--hostname", "127.0.0.1",
                        "--port", "31742"], env=web_env)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
try:
    uvicorn.run(app, host="127.0.0.1", port=31743, access_log=False)
finally:
    web.terminate()
    web.wait(timeout=15)
    shutil.rmtree(state, ignore_errors=True)
