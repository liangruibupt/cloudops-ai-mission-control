"""Tenant-scoped agent tools. Tool results contain untrusted external data."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import HTTPException
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StringConstraints,
    ValidationError,
)
from sqlalchemy.orm import Session

from app.api import incidents, resources
from app.api.schemas.incidents import IncidentCreate, IncidentResponse
from app.api.schemas.resources import ResourceResponse
from app.api.schemas.telemetry import ActivityLogResponse, MetricResponse
from app.auth.dependencies import Principal, require_role
from app.cloud.adapters import ActivityLogFilters, MetricFilters
from app.cloud.queries import query_activity_logs, query_metrics
from app.persistence.models import InvestigationNote, Provider, Role

PositiveId = Annotated[StrictInt, Field(gt=0)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


@dataclass(frozen=True)
class ToolContext:
    principal: Principal
    session: Session

    @property
    def tenant_id(self) -> int:
        return self.principal.tenant_id


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PageArguments(Arguments):
    page: Annotated[StrictInt, Field(ge=1, le=2147483647)] = 1
    page_size: Annotated[StrictInt, Field(ge=1, le=100)] = 20


class ResourceList(PageArguments):
    cloud: Provider | None = None
    resource_type: ShortText | None = None
    region: ShortText | None = None
    state: ShortText | None = None


class ResourceId(Arguments):
    resource_id: PositiveId


class Telemetry(PageArguments):
    resource_id: PositiveId | None = None
    start: datetime | None = None
    end: datetime | None = None
    cloud: Provider | None = None


class ActivityQuery(Telemetry):
    correlation_id: ShortText | None = None
    caller: ShortText | None = None
    operation: ShortText | None = None


class MetricQuery(Telemetry):
    metric_name: ShortText | None = None


class IncidentHistory(PageArguments):
    resource_id: PositiveId | None = None
    severity: ShortText | None = None
    status: ShortText | None = None
    start: datetime | None = None
    end: datetime | None = None


class CreateIncident(Arguments):
    severity: ShortText
    status: ShortText
    detected_at: datetime
    summary: Text
    resource_ids: list[PositiveId] = Field(default_factory=list)
    synthetic: bool = False


class IncidentId(Arguments):
    incident_id: PositiveId


class ApprovalRequest(IncidentId):
    action: Text
    reason: Text


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[Arguments]
    minimum_role: Role
    handler: Callable

    @property
    def input_schema(self) -> dict:
        return self.arguments.model_json_schema()

    def execute(self, context: ToolContext, arguments: object) -> dict:
        try:
            require_role(self.minimum_role)(context.principal)
            if not isinstance(arguments, dict):
                raise TypeError("Arguments must be an object")
            parsed = self.arguments.model_validate_json(json.dumps(arguments), strict=True)
            start, end = getattr(parsed, "start", None), getattr(parsed, "end", None)
            if start and end and incidents.utc(start) > incidents.utc(end):
                raise ValueError("start must not be after end")
            return self.handler(context, parsed)
        except HTTPException as exc:
            code = "forbidden" if exc.status_code == 403 else "not_found"
            return {"error": {"code": code, "message": str(exc.detail)}}
        except (ValidationError, ValueError, TypeError) as exc:
            return {"error": {"code": "invalid_arguments", "message": str(exc)}}


def _list_resources(context: ToolContext, args: ResourceList) -> dict:
    page = resources.list_resources(
        context.principal, context.session, q=None, cloud=args.cloud, type=args.resource_type,
        region=args.region, status=args.state, tag=None, sort="id",
        page=args.page, page_size=args.page_size,
    )
    return page.model_dump(mode="json")


def _resource(context: ToolContext, args: ResourceId) -> dict:
    item = resources.get_resource(args.resource_id, context.principal, context.session)
    return ResourceResponse.model_validate(item).model_dump(mode="json")


def _activity(context: ToolContext, args: ActivityQuery) -> dict:
    if args.resource_id is not None:
        resources.get_resource(args.resource_id, context.principal, context.session)
    filters = ActivityLogFilters(
        args.resource_id, args.start, args.end, args.correlation_id, args.caller, args.operation
    )
    items, total = query_activity_logs(
        context.session, context.tenant_id, filters, args.page, args.page_size, args.cloud
    )
    return {
        "items": [ActivityLogResponse.model_validate(item).model_dump(mode="json") for item in items],
        "total": total, "page": args.page, "page_size": args.page_size,
    }


def _metrics(context: ToolContext, args: MetricQuery) -> dict:
    if args.resource_id is not None:
        resources.get_resource(args.resource_id, context.principal, context.session)
    filters = MetricFilters(args.resource_id, args.metric_name, args.start, args.end)
    items, total = query_metrics(
        context.session, context.tenant_id, filters, args.page, args.page_size, args.cloud
    )
    return {
        "items": [MetricResponse.model_validate(item).model_dump(mode="json") for item in items],
        "total": total, "page": args.page, "page_size": args.page_size,
    }


def _history(context: ToolContext, args: IncidentHistory) -> dict:
    if args.resource_id is not None:
        resources.get_resource(args.resource_id, context.principal, context.session)
    page = incidents.list_incidents(
        context.principal, context.session, severity=args.severity, status=args.status,
        resource_id=args.resource_id, start=args.start, end=args.end, sort="-detected_at",
        page=args.page, page_size=args.page_size,
    )
    return page.model_dump(mode="json")


def _create(context: ToolContext, args: CreateIncident) -> dict:
    body = IncidentCreate.model_validate(args.model_dump())
    item = incidents.create_incident(body, context.principal, context.session)
    result = IncidentResponse.model_validate(item).model_dump(mode="json")
    result["resource_ids"] = sorted(set(args.resource_ids))
    return result


def _report(context: ToolContext, args: IncidentId) -> dict:
    return incidents.incident_detail(args.incident_id, context.principal, context.session).model_dump(
        mode="json"
    )


def _remediation(context: ToolContext, args: IncidentId) -> dict:
    report = _report(context, args)
    if not report["recommended_remediation"]:
        return {"error": {"code": "missing_data", "message": "No stored remediation available"}}
    return {
        "incident_id": args.incident_id,
        "recommended_remediation": report["recommended_remediation"],
        "resource_ids": report["resource_ids"],
        "evidence": report["evidence"],
    }


def _approval(context: ToolContext, args: ApprovalRequest) -> dict:
    incidents.incident_or_404(context.session, context.principal, args.incident_id)
    request = {
        "type": "approval_request", "status": "pending", "action": args.action,
        "reason": args.reason,
    }
    note = InvestigationNote(
        tenant_id=context.tenant_id, incident_id=args.incident_id,
        author=str(context.principal.user_id), timestamp=datetime.now(UTC),
        text=json.dumps(request, sort_keys=True),
    )
    context.session.add(note)
    context.session.commit()
    context.session.refresh(note)
    return {"id": note.id, "incident_id": args.incident_id, **request}


TOOLS = {
    tool.name: tool
    for tool in (
        Tool("list_cloud_resources", "List tenant cloud resources.", ResourceList, Role.viewer, _list_resources),
        Tool("get_resource_details", "Get a tenant resource by ID.", ResourceId, Role.viewer, _resource),
        Tool("query_activity_logs", "Query stored activity events.", ActivityQuery, Role.viewer, _activity),
        Tool("query_cloud_metrics", "Query stored metric samples.", MetricQuery, Role.viewer, _metrics),
        Tool("get_incident_history", "List tenant incidents.", IncidentHistory, Role.viewer, _history),
        Tool("create_incident", "Create an incident.", CreateIncident, Role.operator, _create),
        Tool("generate_incident_report", "Get a report with stored evidence.", IncidentId, Role.viewer, _report),
        Tool("propose_remediation", "Return stored remediation for an incident.", IncidentId, Role.operator, _remediation),
        Tool("request_action_approval", "Record a pending approval request; do not execute it.", ApprovalRequest, Role.operator, _approval),
    )
}


def get_tool_definitions() -> list[dict]:
    return [
        {"name": tool.name, "description": tool.description, "input_schema": tool.input_schema}
        for tool in TOOLS.values()
    ]
