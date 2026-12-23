from sqlalchemy.orm import Session

from app.cloud.adapters import ActivityLogFilters, MetricFilters, get_cloud_adapter
from app.persistence.models import ActivityEvent, MetricSample, Provider


def query_activity_logs(
    session: Session,
    tenant_id: int,
    filters: ActivityLogFilters,
    page: int = 1,
    page_size: int = 20,
    provider: Provider | None = None,
) -> tuple[list[ActivityEvent], int]:
    adapter = get_cloud_adapter(provider, session, tenant_id)
    return adapter.page_activity_logs(filters, (page - 1) * page_size, page_size)


def query_metrics(
    session: Session,
    tenant_id: int,
    filters: MetricFilters,
    page: int = 1,
    page_size: int = 20,
    provider: Provider | None = None,
) -> tuple[list[MetricSample], int]:
    adapter = get_cloud_adapter(provider, session, tenant_id)
    return adapter.page_metrics(filters, (page - 1) * page_size, page_size)
