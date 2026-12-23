from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ActivityLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    resource_id: int
    timestamp: datetime
    correlation_id: str
    caller: str
    operation: str
    payload: dict


class MetricResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    resource_id: int
    metric_name: str
    timestamp: datetime
    value: float


class ActivityLogPage(BaseModel):
    items: list[ActivityLogResponse]
    total: int
    page: int
    page_size: int


class MetricPage(BaseModel):
    items: list[MetricResponse]
    total: int
    page: int
    page_size: int
