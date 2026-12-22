from importlib import metadata

from fastapi import FastAPI

from app.api.routes import router

__all__ = ["app", "create_app", "metadata"]


def create_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    return app


app = create_app()
