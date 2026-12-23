from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas.telemetry import ActivityLogPage, MetricPage
from app.auth.dependencies import Principal, get_principal
from app.cloud.adapters import ActivityLogFilters, MetricFilters
from app.cloud.queries import query_activity_logs, query_metrics
from app.persistence.models import Provider
from app.persistence.session import get_session

router = APIRouter(prefix="/api/v1", tags=["telemetry"])


@router.get("/activity-logs", response_model=ActivityLogPage)
def activity_logs(
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
    resource_id: int | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    correlation_id: str | None = None,
    caller: str | None = None,
    operation: str | None = None,
    cloud: Provider | None = None,
    page: Annotated[int, Query(ge=1, le=2147483647)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ActivityLogPage:
    filters = ActivityLogFilters(resource_id, start, end, correlation_id, caller, operation)
    items, total = query_activity_logs(session, principal.tenant_id, filters, page, page_size, cloud)
    return ActivityLogPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/metrics", response_model=MetricPage)
def metrics(
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
    resource_id: int | None = None,
    metric_name: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    cloud: Provider | None = None,
    page: Annotated[int, Query(ge=1, le=2147483647)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> MetricPage:
    filters = MetricFilters(resource_id, metric_name, start, end)
    items, total = query_metrics(session, principal.tenant_id, filters, page, page_size, cloud)
    return MetricPage(items=items, total=total, page=page, page_size=page_size)
