from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.schemas.cost import (
    AnomalyResponse,
    GroupResponse,
    IdleResponse,
    Overview,
    ProviderResponse,
    RecommendationResponse,
    TrendResponse,
)
from app.auth.dependencies import Principal, get_principal, scoped_select
from app.domain.cost import detect_anomalies, detect_idle_resources
from app.persistence.models import CloudAccount, CostRecord, MetricSample, Resource
from app.persistence.session import get_session

router = APIRouter(prefix="/api/v1/cost", tags=["cost"])
PrincipalDep = Annotated[Principal, Depends(get_principal)]
SessionDep = Annotated[Session, Depends(get_session)]
DateParam = Annotated[date | None, Query(ge=date(1, 4, 1), le=date(9999, 11, 30))]


def _costs(session: Session, principal: Principal, start: date, end: date) -> list[CostRecord]:
    resources = scoped_select(Resource, principal).with_only_columns(Resource.id)
    accounts = scoped_select(CloudAccount, principal).with_only_columns(CloudAccount.id)
    statement = scoped_select(CostRecord, principal).where(
        CostRecord.is_simulated.is_(True),
        CostRecord.date >= start,
        CostRecord.date <= end,
        CostRecord.cloud_account_id.in_(accounts),
        or_(CostRecord.resource_id.is_(None), CostRecord.resource_id.in_(resources)),
        or_(CostRecord.resource_group_id.is_(None), CostRecord.resource_group_id.in_(resources)),
    )
    return list(session.scalars(statement))


def _month(day: date) -> tuple[date, date]:
    start = day.replace(day=1)
    next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start, next_month - timedelta(days=1)


def _aggregate(records: list[CostRecord], fields: tuple[str, ...]) -> list[dict]:
    totals = defaultdict(Decimal)
    for record in records:
        key = tuple(getattr(record, field) for field in fields)
        totals[key] += record.amount
    return [
        {**dict(zip(fields, key, strict=True)), "amount": amount}
        for key, amount in sorted(totals.items(), key=lambda item: tuple(str(v) for v in item[0]))
    ]


def _idle(session: Session, principal: Principal, end: date) -> list[dict]:
    start = end - timedelta(days=6)
    resources = scoped_select(Resource, principal).with_only_columns(Resource.id)
    statement = scoped_select(MetricSample, principal).where(
        MetricSample.resource_id.in_(resources),
        MetricSample.metric_name == "cpu_percent",
        MetricSample.timestamp >= datetime.combine(start, time.min, tzinfo=UTC),
        MetricSample.timestamp < datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC),
    )
    samples = [(row.resource_id, row.timestamp, row.value) for row in session.scalars(statement)]
    return detect_idle_resources(samples, end)


@router.get("/overview", response_model=Overview)
def overview(principal: PrincipalDep, session: SessionDep, month: DateParam = None):
    start, end = _month(month or datetime.now(UTC).date())
    return {"start_date": start, "end_date": end, "totals": _aggregate(
        _costs(session, principal, start, end), ("currency",)
    )}


@router.get("/by-provider", response_model=ProviderResponse)
def by_provider(principal: PrincipalDep, session: SessionDep, month: DateParam = None):
    start, end = _month(month or datetime.now(UTC).date())
    return {"items": _aggregate(_costs(session, principal, start, end), ("provider", "currency"))}


@router.get("/by-group", response_model=GroupResponse)
def by_group(principal: PrincipalDep, session: SessionDep, month: DateParam = None):
    start, end = _month(month or datetime.now(UTC).date())
    return {"items": _aggregate(
        _costs(session, principal, start, end), ("cloud_account_id", "resource_group_id", "currency")
    )}


@router.get("/trends", response_model=TrendResponse)
def trends(principal: PrincipalDep, session: SessionDep, end_date: DateParam = None):
    end = end_date or datetime.now(UTC).date()
    return {"items": _aggregate(
        _costs(session, principal, end - timedelta(days=29), end), ("date", "currency")
    )}


@router.get("/anomalies", response_model=AnomalyResponse)
def anomalies(principal: PrincipalDep, session: SessionDep, end_date: DateParam = None):
    end = end_date or datetime.now(UTC).date()
    daily = _aggregate(_costs(session, principal, end - timedelta(days=89), end), ("currency", "date"))
    by_currency = defaultdict(dict)
    for item in daily:
        by_currency[item["currency"]][item["date"]] = item["amount"]
    return {"items": [
        {**anomaly, "currency": currency}
        for currency, series in by_currency.items()
        for anomaly in detect_anomalies(series)
    ]}


@router.get("/idle-resources", response_model=IdleResponse)
def idle_resources(principal: PrincipalDep, session: SessionDep, end_date: DateParam = None):
    return {"items": _idle(session, principal, end_date or datetime.now(UTC).date())}


@router.get("/recommendations", response_model=RecommendationResponse)
def recommendations(principal: PrincipalDep, session: SessionDep, end_date: DateParam = None):
    end = end_date or datetime.now(UTC).date()
    idle = _idle(session, principal, end)
    costs = _costs(session, principal, end - timedelta(days=29), end)
    amounts = defaultdict(Decimal)
    observed = defaultdict(set)
    for record in costs:
        if record.resource_id is not None:
            key = (record.resource_id, record.currency)
            amounts[key] += record.amount
            observed[key].add(record.date)
    items = []
    for resource in idle:
        for (resource_id, currency), amount in sorted(amounts.items()):
            if resource_id != resource["resource_id"]:
                continue
            count = len(observed[resource_id, currency])
            items.append({
                "resource_id": resource_id,
                "evidence": f"Average CPU {resource['average_cpu_percent']:.2f}% over 7 days",
                "estimated_savings": {"currency": currency, "amount": amount * 30 / count},
                "assumptions": (
                    "Monthly estimate extrapolates observed daily spend to 30 days; "
                    "assumes all resource costs are avoidable if safely stopped."
                ),
                "confidence": "low",
            })
    return {"items": items}
