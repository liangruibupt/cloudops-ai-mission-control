from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import Principal, require_permission
from app.persistence.models import AutomationExecution
from app.persistence.session import get_session

router = APIRouter(prefix="/api/automation/executions", tags=["automation"])
Reader = Annotated[Principal, Depends(require_permission("automation_read"))]
SessionDep = Annotated[Session, Depends(get_session)]


class ExecutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tenant_id: int
    approval_request_id: int
    attempt: int
    status: str
    started_at: datetime
    finished_at: datetime | None
    error: str | None
    result: dict | None
    compensation_status: str | None
    compensation_result: dict | None
    idempotency_key: str


@router.get("", response_model=list[ExecutionResponse])
def list_executions(
    principal: Reader,
    session: SessionDep,
    approval_request_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    statement = select(AutomationExecution).where(
        AutomationExecution.tenant_id == principal.tenant_id
    )
    if approval_request_id is not None:
        statement = statement.where(
            AutomationExecution.approval_request_id == approval_request_id
        )
    return session.scalars(
        statement.order_by(AutomationExecution.id).offset(offset).limit(limit)
    ).all()


@router.get("/{execution_id}", response_model=ExecutionResponse)
def get_execution(execution_id: int, principal: Reader, session: SessionDep):
    execution = session.scalar(select(AutomationExecution).where(
        AutomationExecution.id == execution_id,
        AutomationExecution.tenant_id == principal.tenant_id,
    ))
    if execution is None:
        raise HTTPException(status_code=404, detail="Automation execution not found")
    return execution
