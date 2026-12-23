from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas.dashboard import (
    DashboardSummary,
    DashboardTimeSeries,
    EstimatedSpend,
    TimeSeriesPoint,
)
from app.auth.dependencies import Principal, get_principal, scoped_select
from app.persistence.models import (
    CostRecord,
    Incident,
    IncidentResource,
    MetricSample,
    Provider,
    Resource,
)
from app.persistence.session import get_session

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])


def _resource_ids(principal: Principal, provider: Provider | None, type: str | None, region: str | None):
    statement = scoped_select(Resource, principal).with_only_columns(Resource.id)
    for column, value in (
        (Resource.provider, provider),
        (Resource.resource_type, type),
        (Resource.region, region),
    ):
        if value is not None:
            statement = statement.where(column == value)
    return statement


def _health_score(active_incidents: int, critical_alerts: int) -> int:
    """Return max(0, 100 - 10 per active incident - 5 per active critical alert)."""
    return max(0, 100 - 10 * active_incidents - 5 * critical_alerts)


@router.get("/summary", response_model=DashboardSummary)
def summary(
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
    provider: Provider | None = None,
    type: Annotated[str | None, Query(min_length=1)] = None,
    region: Annotated[str | None, Query(min_length=1)] = None,
) -> DashboardSummary:
    resource_ids = _resource_ids(principal, provider, type, region)
    filtered = any(value is not None for value in (provider, type, region))
    resources = scoped_select(Resource, principal).where(Resource.id.in_(resource_ids)).subquery()
    total = session.scalar(select(func.count()).select_from(resources))
    distribution = dict(session.execute(
        select(resources.c.provider, func.count()).group_by(resources.c.provider)
    ).all())
    vm_counts = dict(session.execute(
        select(resources.c.state, func.count())
        .where(resources.c.resource_type.in_(("vm", "ec2")))
        .group_by(resources.c.state)
    ).all())

    incidents = scoped_select(Incident, principal).where(
        func.lower(Incident.status).not_in(("resolved", "closed"))
    )
    if filtered:
        incident_ids = select(IncidentResource.incident_id).where(
            IncidentResource.tenant_id == principal.tenant_id,
            IncidentResource.resource_id.in_(resource_ids),
        )
        incidents = incidents.where(Incident.id.in_(incident_ids))
    incidents = incidents.subquery()
    active = session.scalar(select(func.count()).select_from(incidents))
    critical = session.scalar(
        select(func.count()).select_from(incidents).where(func.lower(incidents.c.severity) == "critical")
    )

    today = datetime.now(UTC).date()
    costs = scoped_select(CostRecord, principal).where(
        CostRecord.is_simulated.is_(True),
        CostRecord.date >= today - timedelta(days=29),
        CostRecord.date <= today,
    )
    if filtered:
        costs = costs.where(CostRecord.resource_id.in_(resource_ids))
    costs = costs.subquery()
    amounts = dict(session.execute(
        select(costs.c.currency, func.sum(costs.c.amount)).group_by(costs.c.currency)
    ).all())

    return DashboardSummary(
        total_resources=total,
        running_vms=vm_counts.get("running", 0),
        stopped_vms=vm_counts.get("stopped", 0) + vm_counts.get("deallocated", 0),
        active_incidents=active,
        critical_alerts=critical,
        estimated_monthly_spend=EstimatedSpend(by_currency=amounts),
        distribution_by_provider=distribution,
        health_score=_health_score(active, critical),
    )


@router.get("/timeseries", response_model=DashboardTimeSeries)
def timeseries(
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
    range: Literal["24h", "7d", "30d", "90d"] = "24h",
    provider: Provider | None = None,
    type: Annotated[str | None, Query(min_length=1)] = None,
    region: Annotated[str | None, Query(min_length=1)] = None,
) -> DashboardTimeSeries:
    now = datetime.now(UTC)
    duration = {"24h": timedelta(hours=24), "7d": timedelta(days=7),
                "30d": timedelta(days=30), "90d": timedelta(days=90)}[range]
    samples = session.execute(
        scoped_select(MetricSample, principal)
        .with_only_columns(MetricSample.timestamp, MetricSample.metric_name, MetricSample.value)
        .where(
            MetricSample.resource_id.in_(_resource_ids(principal, provider, type, region)),
            MetricSample.timestamp >= now - duration,
            MetricSample.timestamp <= now,
        )
    )
    buckets: dict[tuple[datetime, str], tuple[float, int]] = {}
    for timestamp, name, value in samples:
        timestamp = timestamp.replace(tzinfo=UTC) if timestamp.tzinfo is None else timestamp.astimezone(UTC)
        bucket = timestamp.replace(minute=0, second=0, microsecond=0)
        if range != "24h":
            bucket = bucket.replace(hour=0)
        total, count = buckets.get((bucket, name), (0.0, 0))
        buckets[bucket, name] = (total + value, count + 1)
    return DashboardTimeSeries(
        range=range,
        points=[
            TimeSeriesPoint(timestamp=timestamp, metric_name=name, average=total / count,
                            sample_count=count)
            for (timestamp, name), (total, count) in sorted(buckets.items())
        ],
    )
