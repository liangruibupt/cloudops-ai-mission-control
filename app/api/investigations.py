from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, update
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal, get_principal, require_role, scoped_select
from app.core.config import Settings, get_settings
from app.persistence.models import Incident, Investigation, InvestigationStep, Role
from app.persistence.session import get_session
from app.workflows.investigations import run_investigation_task

router = APIRouter(prefix="/api/investigations", tags=["investigations"])
PrincipalDep = Annotated[Principal, Depends(get_principal)]
OperatorDep = Annotated[Principal, Depends(require_role(Role.operator))]
SessionDep = Annotated[Session, Depends(get_session)]


class InvestigationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=10000)
    incident_id: int | None = Field(default=None, gt=0)


class StepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sequence: int
    kind: str
    tool_name: str
    arguments: dict
    result_summary: str
    cited_evidence_ids: list[str]
    created_at: datetime


class InvestigationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    created_by: int
    question: str
    incident_id: int | None
    status: str
    progress: int
    result: dict | None
    error: str | None
    provider: str
    is_mock: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    heartbeat_at: datetime | None
    cancel_requested: bool


class InvestigationDetail(InvestigationResponse):
    steps: list[StepResponse]


def response(item: Investigation, steps=None):
    data = {column.name: getattr(item, column.name) for column in Investigation.__table__.columns}
    data["is_mock"] = item.provider == "mock"
    if steps is not None:
        data["steps"] = steps
    return data


def get_item(session: Session, principal: Principal, investigation_id: int):
    item = session.scalar(scoped_select(Investigation, principal).where(
        Investigation.id == investigation_id
    ))
    if item is None:
        raise HTTPException(status_code=404, detail="Investigation not found")
    return item


@router.post("", response_model=InvestigationResponse, status_code=status.HTTP_202_ACCEPTED)
def start(body: InvestigationCreate, principal: OperatorDep, session: SessionDep,
          settings: Annotated[Settings, Depends(get_settings)]):
    if body.incident_id is not None and session.scalar(
        scoped_select(Incident, principal).where(Incident.id == body.incident_id)
    ) is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    item = Investigation(
        tenant_id=principal.tenant_id, created_by=principal.user_id,
        question=body.question, incident_id=body.incident_id, status="queued",
        progress=0, provider=settings.ai_provider,
    )
    session.add(item)
    session.commit()
    session.refresh(item)
    try:
        run_investigation_task.delay(item.id)
    except Exception:  # noqa: BLE001 - broker failure must not leave an unreported queued run
        session.execute(
            update(Investigation).where(Investigation.id == item.id, Investigation.status == "queued")
            .values(status="failed", error="Unable to enqueue investigation.",
                    finished_at=datetime.now(UTC))
        )
        session.commit()
        raise HTTPException(status_code=503, detail="Unable to enqueue investigation") from None
    session.refresh(item)
    return response(item)


@router.get("", response_model=list[InvestigationResponse])
def list_investigations(principal: PrincipalDep, session: SessionDep):
    items = session.scalars(scoped_select(Investigation, principal).order_by(Investigation.id.desc()))
    return [response(item) for item in items]


@router.get("/{investigation_id}", response_model=InvestigationDetail)
def detail(investigation_id: int, principal: PrincipalDep, session: SessionDep):
    item = get_item(session, principal, investigation_id)
    steps = session.scalars(
        scoped_select(InvestigationStep, principal)
        .where(InvestigationStep.investigation_id == item.id)
        .order_by(InvestigationStep.sequence)
    ).all()
    return response(item, steps)


@router.post("/{investigation_id}/cancel", response_model=InvestigationResponse)
def cancel(investigation_id: int, principal: OperatorDep, session: SessionDep):
    get_item(session, principal, investigation_id)
    session.execute(
        update(Investigation)
        .where(Investigation.id == investigation_id, Investigation.tenant_id == principal.tenant_id,
               Investigation.status.in_(["queued", "running"]))
        .values(
            cancel_requested=True,
            finished_at=case((Investigation.status == "queued", datetime.now(UTC)),
                             else_=Investigation.finished_at),
            status=case((Investigation.status == "queued", "cancelled"),
                        else_=Investigation.status),
        )
    )
    session.commit()
    return response(get_item(session, principal, investigation_id))
