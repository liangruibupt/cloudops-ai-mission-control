from importlib import metadata

from fastapi import FastAPI

from app.api.dashboard import router as dashboard_router
from app.api.resources import router as resources_router
from app.api.routes import router

__all__ = ["app", "create_app", "metadata"]


def create_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.include_router(dashboard_router)
    app.include_router(resources_router)
    return app


app = create_app()
