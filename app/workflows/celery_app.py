from celery import Celery

from app.core.config import get_settings

celery_app = Celery(
    "cloudops",
    broker=get_settings().redis_url or "redis://localhost:6379/0",
    include=["app.workflows.investigations"],
)


@celery_app.task
def ping() -> str:
    return "pong"
