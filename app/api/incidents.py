from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas.incidents import (
    IncidentCreate,
    IncidentDetail,
    IncidentPage,
    IncidentResponse,
    InvestigationRequest,
    InvestigationResponse,
    NoteCreate,
    NoteResponse,
    StatusChange,
)
from app.auth.dependencies import (
    Principal,
    get_principal,
    require_permission,
    scoped_select,
)
from app.domain.investigation import investigate_vm_deallocation
from app.persistence.models import (
    ActivityEvent,
    EvidenceItem,
    Incident,
    IncidentEvent,
    IncidentResource,
    InvestigationNote,
    MetricSample,
    Resource,
)
from app.persistence.session import get_session

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])
writer = require_permission("incidents_write")
SORT_FIELDS = {
    "id": Incident.id,
    "severity": Incident.severity,
    "status": Incident.status,
    "detected_at": Incident.detected_at,
}


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.utcoffset() is None else value.astimezone(UTC)


def incident_or_404(session: Session, principal: Principal, incident_id: int) -> Incident:
    incident = session.scalar(scoped_select(Incident, principal).where(Incident.id == incident_id))
    if incident is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident


@router.get("", response_model=IncidentPage)
def list_incidents(
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
    severity: Annotated[str | None, Query(min_length=1)] = None,
    status: Annotated[str | None, Query(min_length=1)] = None,
    resource_id: Annotated[int | None, Query(gt=0)] = None,
    start: datetime | None = None,
    end: datetime | None = None,
    sort: str = "-detected_at",
    page: Annotated[int, Query(ge=1, le=2147483647)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> IncidentPage:
    descending = sort.startswith("-")
    key = sort[1:] if descending else sort
    if key not in SORT_FIELDS or (start and end and utc(start) > utc(end)):
        raise HTTPException(status_code=422, detail="Invalid sort field or time range")
    statement = scoped_select(Incident, principal)
    if severity is not None:
        statement = statement.where(Incident.severity == severity)
    if status is not None:
        statement = statement.where(Incident.status == status)
    if resource_id is not None:
        statement = statement.where(
            select(IncidentResource.incident_id)
            .join(Resource, Resource.id == IncidentResource.resource_id)
            .where(
                IncidentResource.tenant_id == principal.tenant_id,
                IncidentResource.incident_id == Incident.id,
                IncidentResource.resource_id == resource_id,
                Resource.tenant_id == principal.tenant_id,
            ).exists()
        )
    if start is not None:
        statement = statement.where(Incident.detected_at >= utc(start))
    if end is not None:
        statement = statement.where(Incident.detected_at <= utc(end))
    total = session.scalar(select(func.count()).select_from(statement.subquery()))
    column = SORT_FIELDS[key]
    order = column.desc() if descending else column.asc()
    items = session.scalars(
        statement.order_by(order, Incident.id.asc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    return IncidentPage(items=items, total=total, page=page, page_size=page_size)


@router.post("", response_model=IncidentResponse, status_code=201)
def create_incident(
    body: IncidentCreate,
    principal: Annotated[Principal, Depends(writer)],
    session: Annotated[Session, Depends(get_session)],
) -> Incident:
    ids = set(body.resource_ids)
    found = set(session.scalars(scoped_select(Resource, principal).where(Resource.id.in_(ids))))
    if len(found) != len(ids):
        raise HTTPException(status_code=404, detail="Resource not found")
    incident = Incident(
        tenant_id=principal.tenant_id, severity=body.severity, status=body.status,
        detected_at=utc(body.detected_at), summary=body.summary, is_synthetic=body.synthetic,
    )
    session.add(incident)
    session.add_all(
        IncidentResource(tenant_id=principal.tenant_id, incident=incident, resource_id=resource_id)
        for resource_id in sorted(ids)
    )
    session.commit()
    session.refresh(incident)
    return incident


@router.get("/{incident_id}", response_model=IncidentDetail)
def incident_detail(
    incident_id: int,
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
) -> IncidentDetail:
    incident = incident_or_404(session, principal, incident_id)
    tenant_id = principal.tenant_id
    resources = session.scalars(
        select(Resource.id).join(IncidentResource, IncidentResource.resource_id == Resource.id)
        .where(IncidentResource.incident_id == incident_id, IncidentResource.tenant_id == tenant_id,
               Resource.tenant_id == tenant_id).order_by(Resource.id)
    ).all()
    events = session.scalars(
        select(ActivityEvent).join(IncidentEvent, IncidentEvent.event_id == ActivityEvent.id)
        .where(IncidentEvent.incident_id == incident_id, IncidentEvent.tenant_id == tenant_id,
               ActivityEvent.tenant_id == tenant_id)
        .order_by(ActivityEvent.timestamp, ActivityEvent.id)
    ).all()
    evidence = session.scalars(
        select(EvidenceItem).where(
            EvidenceItem.incident_id == incident_id, EvidenceItem.tenant_id == tenant_id,
        ).order_by(EvidenceItem.id)
    ).all()
    timeline = []
    safe_evidence = []
    for item in evidence:
        model = ActivityEvent if item.kind == "observation" else MetricSample
        source_id = item.activity_event_id if item.kind == "observation" else item.metric_sample_id
        source = session.scalar(select(model).where(model.id == source_id, model.tenant_id == tenant_id))
        if source is not None:
            safe_evidence.append(item)
            timeline.append({
                "timestamp": utc(source.timestamp), "kind": item.kind,
                "source_id": source_id, "description": item.description,
            })
    timeline.sort(key=lambda entry: (entry["timestamp"], entry["kind"], entry["source_id"]))
    notes = session.scalars(
        select(InvestigationNote).where(
            InvestigationNote.incident_id == incident_id, InvestigationNote.tenant_id == tenant_id,
        ).order_by(InvestigationNote.timestamp, InvestigationNote.id)
    ).all()
    return IncidentDetail(
        **IncidentResponse.model_validate(incident).model_dump(),
        resource_ids=resources, related_events=events, evidence=safe_evidence, timeline=timeline,
        root_cause_hypothesis=incident.root_cause_hypothesis,
        hypothesis_confidence=incident.hypothesis_confidence,
        recommended_remediation=incident.recommended_remediation, notes=notes,
    )


@router.post("/{incident_id}/notes", response_model=NoteResponse, status_code=201)
def add_note(
    incident_id: int,
    body: NoteCreate,
    principal: Annotated[Principal, Depends(writer)],
    session: Annotated[Session, Depends(get_session)],
) -> InvestigationNote:
    incident_or_404(session, principal, incident_id)
    note = InvestigationNote(
        tenant_id=principal.tenant_id, incident_id=incident_id, author=str(principal.user_id),
        timestamp=datetime.now(UTC), text=body.text,
    )
    session.add(note)
    session.commit()
    session.refresh(note)
    return note


@router.patch("/{incident_id}/status", response_model=IncidentResponse)
def change_status(
    incident_id: int,
    body: StatusChange,
    principal: Annotated[Principal, Depends(writer)],
    session: Annotated[Session, Depends(get_session)],
) -> Incident:
    incident = incident_or_404(session, principal, incident_id)
    incident.status = body.status
    session.commit()
    session.refresh(incident)
    return incident


@router.post("/{incident_id}/investigate", response_model=InvestigationResponse)
def run_investigation(
    incident_id: int,
    body: InvestigationRequest,
    principal: Annotated[Principal, Depends(writer)],
    session: Annotated[Session, Depends(get_session)],
) -> InvestigationResponse:
    incident = incident_or_404(session, principal, incident_id)
    try:
        result = investigate_vm_deallocation(
            session, principal.tenant_id, body.resource_id, incident.id, body.when,
        )
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    response = InvestigationResponse(
        timeline=result.timeline, caller=result.caller, hypothesis=result.hypothesis,
        missing_evidence=result.missing_evidence, next_steps=result.next_steps,
        confidence=result.confidence, synthetic=incident.is_synthetic,
    )
    session.commit()
    return response
