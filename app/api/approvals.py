from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.auth.dependencies import (
    Principal,
    get_principal,
    require_permission,
    scoped_select,
)
from app.core.audit import record_audit
from app.domain import approvals
from app.persistence.models import (
    ApprovalOperation,
    ApprovalRequest,
    ApprovalSource,
    ApprovalStatus,
)
from app.persistence.session import get_session

router = APIRouter(prefix="/api/approvals", tags=["approvals"])
Reader = Annotated[Principal, Depends(get_principal)]
Writer = Annotated[Principal, Depends(require_permission("approval_request"))]
Decider = Annotated[Principal, Depends(require_permission("approval_decide"))]
SessionDep = Annotated[Session, Depends(get_session)]


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    requester_user_id: int
    source: ApprovalSource
    investigation_id: int | None
    operation: ApprovalOperation
    target_resource_id: int | None
    params: dict
    change_preview: dict
    status: ApprovalStatus
    expires_at: datetime
    decided_by_user_id: int | None
    decided_at: datetime | None
    decision_comment: str | None
    idempotency_key: str
    created_at: datetime
    updated_at: datetime


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    comment: str = Field(min_length=1)


@router.post("", response_model=ApprovalResponse, status_code=201)
def create(body: approvals.ApprovalCreate, principal: Writer, session: SessionDep):
    try:
        return approvals.create_request(session, principal, body, ApprovalSource.user)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("", response_model=list[ApprovalResponse])
def list_requests(
    principal: Reader, session: SessionDep, status: ApprovalStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    approvals.expire_pending(session, principal.tenant_id)
    statement = scoped_select(ApprovalRequest, principal)
    if status is not None:
        statement = statement.where(ApprovalRequest.status == status)
    return session.scalars(statement.order_by(ApprovalRequest.id).offset(offset).limit(limit)).all()


@router.get("/{request_id}", response_model=ApprovalResponse)
def get(request_id: int, principal: Reader, session: SessionDep):
    return approvals.get_request(session, principal, request_id)


def _decide(request_id: int, body: Decision, principal: Principal, session: Session,
            destination: ApprovalStatus):
    item = approvals.get_request(session, principal, request_id)
    try:
        item = approvals.transition(session, item, destination, principal=principal,
                                    comment=body.comment)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if destination == ApprovalStatus.approved:
        try:
            from app.workflows.automation import enqueue_automation

            enqueue_automation(item.id)
        except Exception:  # noqa: BLE001
            record_audit(
                session, tenant_id=item.tenant_id, actor_user_id=principal.user_id,
                event_type="automation.enqueue", action="enqueue", outcome="failure",
                resource_type="approval_request", resource_id=str(item.id),
                details={"error": "Automation enqueue failed; will retry."},
            )
    return item


@router.post("/{request_id}/approve", response_model=ApprovalResponse)
def approve(request_id: int, body: Decision, principal: Decider, session: SessionDep):
    return _decide(request_id, body, principal, session, ApprovalStatus.approved)


@router.post("/{request_id}/reject", response_model=ApprovalResponse)
def reject(request_id: int, body: Decision, principal: Decider, session: SessionDep):
    return _decide(request_id, body, principal, session, ApprovalStatus.rejected)
