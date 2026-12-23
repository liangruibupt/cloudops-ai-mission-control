from importlib import metadata

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.audit import router as audit_router
from app.api.dashboard import router as dashboard_router
from app.api.incidents import router as incidents_router
from app.api.resources import router as resources_router
from app.api.routes import router
from app.api.telemetry import router as telemetry_router
from app.core.config import get_settings
from app.core.redaction import RedactResponses, install_log_redaction

__all__ = ["app", "create_app", "metadata"]


def create_app() -> FastAPI:
    install_log_redaction()
    settings = get_settings()
    if settings.auth_mode == "dev" and (settings.app_env or "").lower() in {"prod", "production"}:
        raise RuntimeError("Development authentication is not allowed in production")
    app = FastAPI()
    app.add_middleware(RedactResponses)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.include_router(audit_router)
    app.include_router(router)
    app.include_router(dashboard_router)
    app.include_router(incidents_router)
    app.include_router(resources_router)
    app.include_router(telemetry_router)
    return app


app = create_app()
