from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel


class EstimatedSpend(BaseModel):
    by_currency: dict[str, Decimal]
    simulated: bool = True


class DashboardSummary(BaseModel):
    total_resources: int
    running_vms: int
    stopped_vms: int
    active_incidents: int
    critical_alerts: int
    estimated_monthly_spend: EstimatedSpend
    distribution_by_provider: dict[str, int]
    health_score: int


class TimeSeriesPoint(BaseModel):
    timestamp: datetime
    metric_name: str
    average: float
    sample_count: int


class DashboardTimeSeries(BaseModel):
    range: str
    points: list[TimeSeriesPoint]
