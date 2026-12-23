from importlib import metadata

from fastapi import FastAPI

from app.api.dashboard import router as dashboard_router
from app.api.incidents import router as incidents_router
from app.api.resources import router as resources_router
from app.api.routes import router
from app.api.telemetry import router as telemetry_router

__all__ = ["app", "create_app", "metadata"]


def create_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.include_router(dashboard_router)
    app.include_router(incidents_router)
    app.include_router(resources_router)
    app.include_router(telemetry_router)
    return app


app = create_app()
