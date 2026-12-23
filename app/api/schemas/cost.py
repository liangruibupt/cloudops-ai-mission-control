from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.persistence.models import Provider


class SimulatedResponse(BaseModel):
    simulated: Literal[True] = True
    label: str = "Simulated/estimated data, not actual billing"


class Amount(BaseModel):
    currency: str
    amount: Decimal


class Overview(SimulatedResponse):
    start_date: date
    end_date: date
    totals: list[Amount]


class ProviderAmount(Amount):
    provider: Provider


class GroupAmount(Amount):
    cloud_account_id: int
    resource_group_id: int | None


class DailyAmount(Amount):
    date: date


class Anomaly(DailyAmount):
    baseline: float


class IdleResource(BaseModel):
    resource_id: int
    average_cpu_percent: float
    days: int


class Recommendation(BaseModel):
    resource_id: int
    evidence: str
    estimated_savings: Amount
    assumptions: str
    confidence: Literal["low", "medium", "high"]


class ProviderResponse(SimulatedResponse):
    items: list[ProviderAmount]


class GroupResponse(SimulatedResponse):
    items: list[GroupAmount]


class TrendResponse(SimulatedResponse):
    items: list[DailyAmount]


class AnomalyResponse(SimulatedResponse):
    items: list[Anomaly]


class IdleResponse(SimulatedResponse):
    items: list[IdleResource]


class RecommendationResponse(SimulatedResponse):
    items: list[Recommendation]
