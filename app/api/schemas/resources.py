from datetime import datetime

from pydantic import BaseModel, ConfigDict, computed_field

from app.persistence.models import Provider


class ResourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: Provider
    cloud_account_id: int
    region: str
    resource_type: str
    state: str
    tags: dict
    last_synced_at: datetime | None

    @computed_field
    @property
    def name(self) -> str | None:
        value = self.tags.get("name")
        return value if isinstance(value, str) else None


class ResourcePage(BaseModel):
    items: list[ResourceResponse]
    total: int
    page: int
    page_size: int


class ResourceRelationshipResponse(BaseModel):
    relationship_type: str
    resource: ResourceResponse


class ResourceActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    caller: str
    operation: str
    timestamp: datetime
    correlation_id: str
