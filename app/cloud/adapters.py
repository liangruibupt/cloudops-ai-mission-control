from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.models import ActivityEvent, MetricSample, Provider, Resource


@dataclass(frozen=True)
class ActivityLogFilters:
    resource_id: int | None = None
    start: datetime | None = None
    end: datetime | None = None
    correlation_id: str | None = None
    caller: str | None = None
    operation: str | None = None


@dataclass(frozen=True)
class MetricFilters:
    resource_id: int | None = None
    metric_name: str | None = None
    start: datetime | None = None
    end: datetime | None = None


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.utcoffset() is not None else value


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
        correlation_id: str | None = None,
        caller: str | None = None,
        operation: str | None = None,
    ) -> list[ActivityEvent]: ...

    @abstractmethod
    def query_metrics(
        self,
        resource_id: int | None = None,
        metric_name: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[MetricSample]: ...

    @abstractmethod
    def page_activity_logs(
        self, filters: ActivityLogFilters, offset: int, limit: int
    ) -> tuple[list[ActivityEvent], int]: ...

    @abstractmethod
    def page_metrics(
        self, filters: MetricFilters, offset: int, limit: int
    ) -> tuple[list[MetricSample], int]: ...


class AzureAdapter(CloudAdapter):
    """Interface for a future Azure integration."""


class AwsAdapter(CloudAdapter):
    """Interface for a future AWS integration."""


class SimulatedCloudAdapter(CloudAdapter):
    def __init__(self, session: Session, tenant_id: int, provider: Provider | None):
        self.session = session
        self.tenant_id = tenant_id
        self.provider = Provider(provider) if provider is not None else None

    def list_resources(self) -> list[Resource]:
        statement = (
            select(Resource)
            .where(
                Resource.tenant_id == self.tenant_id,
            )
            .order_by(Resource.id)
        )
        if self.provider is not None:
            statement = statement.where(Resource.provider == self.provider)
        return list(self.session.scalars(statement))

    def get_resource(self, resource_id: int) -> Resource | None:
        statement = select(Resource).where(
            Resource.id == resource_id,
            Resource.tenant_id == self.tenant_id,
        )
        if self.provider is not None:
            statement = statement.where(Resource.provider == self.provider)
        return self.session.scalar(statement)

    def query_activity_logs(
        self,
        resource_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        correlation_id: str | None = None,
        caller: str | None = None,
        operation: str | None = None,
    ) -> list[ActivityEvent]:
        statement = self._activity_statement(
            ActivityLogFilters(resource_id, start, end, correlation_id, caller, operation)
        )
        return list(self.session.scalars(statement))

    def _activity_statement(self, filters: ActivityLogFilters):
        statement = (
            select(ActivityEvent)
            .join(Resource, ActivityEvent.resource_id == Resource.id)
            .where(
                ActivityEvent.tenant_id == self.tenant_id,
                Resource.tenant_id == self.tenant_id,
            )
        )
        if self.provider is not None:
            statement = statement.where(Resource.provider == self.provider)
        for column, value in (
            (ActivityEvent.resource_id, filters.resource_id),
            (ActivityEvent.correlation_id, filters.correlation_id),
            (ActivityEvent.caller, filters.caller),
            (ActivityEvent.operation, filters.operation),
        ):
            if value is not None:
                statement = statement.where(column == value)
        if filters.start is not None:
            statement = statement.where(ActivityEvent.timestamp >= _utc(filters.start))
        if filters.end is not None:
            statement = statement.where(ActivityEvent.timestamp <= _utc(filters.end))
        return statement.order_by(ActivityEvent.timestamp, ActivityEvent.id)

    def query_metrics(
        self,
        resource_id: int | None = None,
        metric_name: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[MetricSample]:
        statement = self._metric_statement(MetricFilters(resource_id, metric_name, start, end))
        return list(self.session.scalars(statement))

    def _metric_statement(self, filters: MetricFilters):
        statement = (
            select(MetricSample)
            .join(Resource, MetricSample.resource_id == Resource.id)
            .where(
                MetricSample.tenant_id == self.tenant_id,
                Resource.tenant_id == self.tenant_id,
            )
        )
        if self.provider is not None:
            statement = statement.where(Resource.provider == self.provider)
        if filters.resource_id is not None:
            statement = statement.where(MetricSample.resource_id == filters.resource_id)
        if filters.metric_name is not None:
            statement = statement.where(MetricSample.metric_name == filters.metric_name)
        if filters.start is not None:
            statement = statement.where(MetricSample.timestamp >= _utc(filters.start))
        if filters.end is not None:
            statement = statement.where(MetricSample.timestamp <= _utc(filters.end))
        return statement.order_by(MetricSample.timestamp, MetricSample.id)

    def page_activity_logs(
        self, filters: ActivityLogFilters, offset: int, limit: int
    ) -> tuple[list[ActivityEvent], int]:
        statement = self._activity_statement(filters)
        total = self.session.scalar(
            select(func.count()).select_from(statement.order_by(None).subquery())
        )
        return list(self.session.scalars(statement.offset(offset).limit(limit))), total

    def page_metrics(
        self, filters: MetricFilters, offset: int, limit: int
    ) -> tuple[list[MetricSample], int]:
        statement = self._metric_statement(filters)
        total = self.session.scalar(
            select(func.count()).select_from(statement.order_by(None).subquery())
        )
        return list(self.session.scalars(statement.offset(offset).limit(limit))), total


def get_cloud_adapter(
    provider: Provider | str | None, session: Session, tenant_id: int
) -> CloudAdapter:
    return SimulatedCloudAdapter(session, tenant_id, provider)
