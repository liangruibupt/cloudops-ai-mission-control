from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.api.schemas.telemetry import ActivityLogResponse

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class IncidentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: ShortText
    status: ShortText
    detected_at: datetime
    summary: Text
    resource_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)
    synthetic: bool = False


class NoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Text


class StatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: ShortText


class InvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_id: Annotated[int, Field(gt=0)]
    when: datetime


class IncidentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    severity: str
    status: str
    detected_at: datetime
    summary: str
    synthetic: bool = Field(validation_alias="is_synthetic")


class IncidentPage(BaseModel):
    items: list[IncidentResponse]
    total: int
    page: int
    page_size: int


class NoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    author: str
    timestamp: datetime
    text: str


class EvidenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    activity_event_id: int | None
    metric_sample_id: int | None
    description: str


class TimelineEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    timestamp: datetime
    kind: str
    source_id: int
    description: str


class IncidentDetail(IncidentResponse):
    resource_ids: list[int]
    timeline: list[TimelineEntry]
    related_events: list[ActivityLogResponse]
    evidence: list[EvidenceResponse]
    root_cause_hypothesis: str | None
    hypothesis_confidence: str | None
    recommended_remediation: str | None
    notes: list[NoteResponse]


class InvestigationResponse(BaseModel):
    timeline: list[TimelineEntry]
    caller: str | None
    hypothesis: str | None
    missing_evidence: list[str]
    next_steps: list[str]
    confidence: str
    synthetic: bool
