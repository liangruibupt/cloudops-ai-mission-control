from celery import Celery

from app.core.config import get_settings

celery_app = Celery(
    "cloudops",
    broker=get_settings().redis_url or "redis://localhost:6379/0",
    include=["app.workflows.investigations", "app.workflows.automation"],
)

celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    broker_transport_options={"visibility_timeout": 900},
    beat_schedule={
        "reconcile-stale-investigations": {
            "task": "app.workflows.investigations.reconcile_stale_investigations",
            "schedule": 60.0,
        },
        "recover-automation-executions": {
            "task": "app.workflows.automation.recover_automation",
            "schedule": 60.0,
        },
    },
)


@celery_app.task
def ping() -> str:
    return "pong"
