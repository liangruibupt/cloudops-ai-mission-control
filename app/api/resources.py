from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from app.api.schemas.resources import (
    ResourceActivityResponse,
    ResourcePage,
    ResourceRelationshipResponse,
    ResourceResponse,
)
from app.auth.dependencies import Principal, get_principal, scoped_select
from app.persistence.models import (
    ActivityEvent,
    Provider,
    Resource,
    ResourceRelationship,
)
from app.persistence.session import get_session

router = APIRouter(prefix="/api/v1/resources", tags=["resources"])

SORT_FIELDS = {
    "id": Resource.id,
    "name": Resource.tags["name"].as_string(),
    "provider": Resource.provider,
    "cloud_account_id": Resource.cloud_account_id,
    "region": Resource.region,
    "resource_type": Resource.resource_type,
    "state": Resource.state,
    "last_synced_at": Resource.last_synced_at,
}


@router.get("", response_model=ResourcePage)
def list_resources(
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
    q: Annotated[str | None, Query(min_length=1)] = None,
    cloud: Provider | None = None,
    type: Annotated[str | None, Query(min_length=1)] = None,
    region: Annotated[str | None, Query(min_length=1)] = None,
    status: Annotated[str | None, Query(min_length=1)] = None,
    tag: Annotated[list[str] | None, Query()] = None,
    sort: str = "id",
    page: Annotated[int, Query(ge=1, le=2147483647)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ResourcePage:
    """Search IDs and tags case-insensitively; names come from the name tag.

    All repeated tag filters must match. Sort by a listed resource field, prefixing
    with "-" for descending order. Cloud accounts are identified by their local ID.
    """
    descending = sort.startswith("-")
    sort_key = sort[1:] if descending else sort
    if sort_key not in SORT_FIELDS:
        raise HTTPException(status_code=422, detail="Invalid sort field")

    statement = scoped_select(Resource, principal)
    if q is not None:
        statement = statement.where(
            or_(
                cast(Resource.id, String).icontains(q, autoescape=True),
                cast(Resource.tags, String).icontains(q, autoescape=True),
            )
        )
    for column, value in (
        (Resource.provider, cloud),
        (Resource.resource_type, type),
        (Resource.region, region),
        (Resource.state, status),
    ):
        if value is not None:
            statement = statement.where(column == value)
    for item in tag or []:
        key, separator, value = item.partition(":")
        if not separator or not key or not value:
            raise HTTPException(status_code=422, detail="Tags must have the form key:value")
        statement = statement.where(Resource.tags[key].as_string() == value)

    total = session.scalar(select(func.count()).select_from(statement.subquery()))
    sort_column = SORT_FIELDS[sort_key]
    order = sort_column.desc() if descending else sort_column.asc()
    statement = statement.order_by(order.nulls_last(), Resource.id.asc())
    items = session.scalars(statement.offset((page - 1) * page_size).limit(page_size)).all()
    return ResourcePage(items=items, total=total, page=page, page_size=page_size)


@router.get("/{resource_id}", response_model=ResourceResponse)
def get_resource(
    resource_id: int,
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
) -> Resource:
    resource = session.scalar(scoped_select(Resource, principal).where(Resource.id == resource_id))
    if resource is None:
        raise HTTPException(status_code=404, detail="Resource not found")
    return resource


@router.get("/{resource_id}/activity", response_model=list[ResourceActivityResponse])
def get_resource_activity(
    resource_id: int,
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[ActivityEvent]:
    """Return recent activity, breaking timestamp ties by descending event ID."""
    get_resource(resource_id, principal, session)
    statement = (
        scoped_select(ActivityEvent, principal)
        .where(ActivityEvent.resource_id == resource_id)
        .order_by(ActivityEvent.timestamp.desc(), ActivityEvent.id.desc())
        .limit(limit)
    )
    return list(session.scalars(statement))


@router.get("/{resource_id}/relationships", response_model=list[ResourceRelationshipResponse])
def get_resource_relationships(
    resource_id: int,
    principal: Annotated[Principal, Depends(get_principal)],
    session: Annotated[Session, Depends(get_session)],
) -> list[ResourceRelationshipResponse]:
    get_resource(resource_id, principal, session)
    statement = (
        scoped_select(Resource, principal)
        .join(ResourceRelationship, ResourceRelationship.related_resource_id == Resource.id)
        .where(
            ResourceRelationship.tenant_id == principal.tenant_id,
            ResourceRelationship.resource_id == resource_id,
        )
        .order_by(Resource.id)
    )
    return [
        ResourceRelationshipResponse(relationship_type=kind, resource=resource)
        for resource, kind in session.execute(
            statement.add_columns(ResourceRelationship.relationship_type)
        )
    ]
