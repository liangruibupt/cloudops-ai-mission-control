from abc import ABC, abstractmethod
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import ActivityEvent, MetricSample, Provider, Resource


class CloudAdapter(ABC):
    @abstractmethod
    def list_resources(self) -> list[Resource]: ...

    @abstractmethod
    def get_resource(self, resource_id: int) -> Resource | None: ...

    @abstractmethod
    def query_activity_logs(
        self,
        resource_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[ActivityEvent]: ...

    @abstractmethod
    def query_metrics(
        self,
        resource_id: int | None = None,
        metric_name: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[MetricSample]: ...


class AzureAdapter(CloudAdapter):
    """Interface for a future Azure integration."""


class AwsAdapter(CloudAdapter):
    """Interface for a future AWS integration."""


class SimulatedCloudAdapter(CloudAdapter):
    def __init__(self, session: Session, tenant_id: int, provider: Provider):
        self.session = session
        self.tenant_id = tenant_id
        self.provider = Provider(provider)

    def list_resources(self) -> list[Resource]:
        statement = (
            select(Resource)
            .where(
                Resource.tenant_id == self.tenant_id,
                Resource.provider == self.provider,
            )
            .order_by(Resource.id)
        )
        return list(self.session.scalars(statement))

    def get_resource(self, resource_id: int) -> Resource | None:
        return self.session.scalar(
            select(Resource).where(
                Resource.id == resource_id,
                Resource.tenant_id == self.tenant_id,
                Resource.provider == self.provider,
            )
        )

    def query_activity_logs(
        self,
        resource_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[ActivityEvent]:
        statement = (
            select(ActivityEvent)
            .join(Resource, ActivityEvent.resource_id == Resource.id)
            .where(
                ActivityEvent.tenant_id == self.tenant_id,
                Resource.tenant_id == self.tenant_id,
                Resource.provider == self.provider,
            )
        )
        if resource_id is not None:
            statement = statement.where(ActivityEvent.resource_id == resource_id)
        if start is not None:
            statement = statement.where(ActivityEvent.timestamp >= start)
        if end is not None:
            statement = statement.where(ActivityEvent.timestamp <= end)
        return list(
            self.session.scalars(statement.order_by(ActivityEvent.timestamp, ActivityEvent.id))
        )

    def query_metrics(
        self,
        resource_id: int | None = None,
        metric_name: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[MetricSample]:
        statement = (
            select(MetricSample)
            .join(Resource, MetricSample.resource_id == Resource.id)
            .where(
                MetricSample.tenant_id == self.tenant_id,
                Resource.tenant_id == self.tenant_id,
                Resource.provider == self.provider,
            )
        )
        if resource_id is not None:
            statement = statement.where(MetricSample.resource_id == resource_id)
        if metric_name is not None:
            statement = statement.where(MetricSample.metric_name == metric_name)
        if start is not None:
            statement = statement.where(MetricSample.timestamp >= start)
        if end is not None:
            statement = statement.where(MetricSample.timestamp <= end)
        return list(
            self.session.scalars(statement.order_by(MetricSample.timestamp, MetricSample.id))
        )


def get_cloud_adapter(
    provider: Provider | str, session: Session, tenant_id: int
) -> CloudAdapter:
    return SimulatedCloudAdapter(session, tenant_id, Provider(provider))
