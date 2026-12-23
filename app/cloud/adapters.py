import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.persistence.models import (
    ActivityEvent,
    CloudAccount,
    MetricSample,
    Provider,
    Resource,
)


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

    def start_vm(self, resource_id: int) -> Resource | None:
        raise NotImplementedError

    def stop_vm(self, resource_id: int) -> Resource | None:
        raise NotImplementedError

    def restart_vm(self, resource_id: int) -> Resource | None:
        raise NotImplementedError

    def add_tag(self, resource_id: int, key: str, value: str) -> Resource | None:
        raise NotImplementedError

    def remove_tag(self, resource_id: int, key: str) -> Resource | None:
        raise NotImplementedError


class AzureAdapter(CloudAdapter):
    """Azure Resource Manager, Monitor, and Activity Logs integration."""

    def __init__(
        self,
        session: Session,
        tenant_id: int,
        subscription_id: str,
        credential: Any | None = None,
    ):
        from azure.identity import DefaultAzureCredential
        from azure.mgmt.compute import ComputeManagementClient
        from azure.mgmt.monitor import MonitorManagementClient
        from azure.mgmt.network import NetworkManagementClient
        from azure.mgmt.resource.resources import ResourceManagementClient

        self.session = session
        self.tenant_id = tenant_id
        self.subscription_id = subscription_id
        self.credential = credential or DefaultAzureCredential()
        self._resources = ResourceManagementClient(self.credential, subscription_id)
        self._compute = ComputeManagementClient(self.credential, subscription_id)
        self._network = NetworkManagementClient(self.credential, subscription_id)
        self._monitor = MonitorManagementClient(self.credential, subscription_id)
        self._resource_ids: dict[int, str] = {}
        self._tag_cache: dict[str, dict[str, str]] = {}
        self._account_id: int | None = None

    def _domain_resource(
        self,
        external_id: str,
        name: str,
        resource_type: str,
        location: str | None,
        state: str | None,
        tags: Any,
    ) -> Resource:
        resource_id = _stable_resource_id(external_id)
        self._resource_ids[resource_id] = external_id
        mapped_tags = self._tag_cache.get(external_id, _tags_dict(tags)).copy()
        return Resource(
            id=resource_id,
            tenant_id=self.tenant_id,
            cloud_account_id=self._cloud_account_id(),
            provider=Provider.azure,
            resource_type=resource_type,
            region=location or "global",
            state=state or "unknown",
            tags=mapped_tags,
            last_synced_at=datetime.now(UTC),
        )

    def _cloud_account_id(self) -> int:
        if self._account_id is None:
            self._account_id = self.session.scalar(
                select(CloudAccount.id).where(
                    CloudAccount.tenant_id == self.tenant_id,
                    CloudAccount.provider == Provider.azure,
                )
            ) or 0
        return self._account_id

    def list_resources(self) -> list[Resource]:
        resources = [
            self._domain_resource(
                group.id,
                group.name,
                "resource_group",
                group.location,
                "available",
                group.tags,
            )
            for group in self._resources.resource_groups.list()
        ]
        resources.append(
            self._domain_resource(
                f"/subscriptions/{self.subscription_id}",
                self.subscription_id,
                "subscription",
                None,
                "available",
                {},
            )
        )
        resources.extend(
            self._domain_resource(
                vm.id,
                vm.name,
                "vm",
                vm.location,
                _azure_vm_state(vm),
                vm.tags,
            )
            for vm in self._compute.virtual_machines.list_all(expand="instanceView")
        )
        resources.extend(
            self._domain_resource(
                network.id,
                network.name,
                "vnet",
                network.location,
                getattr(network, "provisioning_state", None),
                network.tags,
            )
            for network in self._network.virtual_networks.list_all()
        )
        resources.extend(
            self._domain_resource(
                disk.id,
                disk.name,
                "managed_disk",
                disk.location,
                getattr(disk, "disk_state", None),
                disk.tags,
            )
            for disk in self._compute.disks.list()
        )
        return resources

    def get_resource(self, resource_id: int) -> Resource | None:
        return next((r for r in self.list_resources() if r.id == resource_id), None)

    def query_activity_logs(
        self,
        resource_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        correlation_id: str | None = None,
        caller: str | None = None,
        operation: str | None = None,
    ) -> list[ActivityEvent]:
        resources = {resource.id: resource for resource in self.list_resources()}
        resource_by_external = {
            external_id.lower(): resource
            for resource_id, external_id in self._resource_ids.items()
            if (resource := resources.get(resource_id)) is not None
        }
        selected = resources.get(resource_id) if resource_id is not None else None
        if resource_id is not None and selected is None:
            return []
        time_filter = _azure_time_filter(start, end)
        events = []
        for event in self._monitor.activity_logs.list(filter=time_filter):
            external_id = str(_value(event, "resource_id", "resourceId", default=""))
            resource = resource_by_external.get(external_id.lower())
            if resource is None or (selected is not None and selected.id != resource.id):
                continue
            operation_name = _nested_value(event, "operation_name", "value") or _nested_value(
                event, "operationName", "value"
            )
            event_caller = _value(event, "caller", default="unknown")
            correlation = _value(event, "correlation_id", "correlationId", default="")
            if correlation_id is not None and correlation != correlation_id:
                continue
            if caller is not None and event_caller != caller:
                continue
            if operation is not None and operation_name != operation:
                continue
            timestamp = _datetime(
                _value(event, "event_timestamp", "eventTimestamp", default=datetime.now(UTC))
            )
            events.append(
                ActivityEvent(
                    tenant_id=self.tenant_id,
                    resource_id=resource.id,
                    correlation_id=correlation or "",
                    caller=event_caller or "unknown",
                    operation=operation_name or "unknown",
                    timestamp=timestamp,
                    payload={
                        "status": _nested_value(event, "status", "value")
                        or _nested_value(event, "status", "localized_value"),
                        "resource_id": external_id,
                    },
                )
            )
        return _filter_events(events, start, end)

    def query_metrics(
        self,
        resource_id: int | None = None,
        metric_name: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[MetricSample]:
        resources = [
            resource
            for resource in self.list_resources()
            if resource.resource_type in {"vm", "managed_disk", "vnet"}
            and (resource_id is None or resource.id == resource_id)
        ]
        if resource_id is not None and not resources:
            return []
        if start is None or end is None:
            end = end or datetime.now(UTC)
            start = start or end - timedelta(hours=1)
        samples = []
        for resource in resources:
            external_id = self._resource_ids[resource.id]
            response = self._monitor.metrics.list(
                external_id,
                timespan=f"{_utc(start).isoformat()}/{_utc(end).isoformat()}",
                interval="PT5M",
                metricnames=metric_name or "Percentage CPU",
                aggregation="Average",
            )
            for metric in _value(response, "value", default=[]):
                name = _value(metric, "name", default={})
                name = _value(name, "value", default=metric_name or "Percentage CPU")
                for series in _value(metric, "timeseries", default=[]):
                    for point in _value(series, "data", default=[]):
                        value = _value(point, "average")
                        timestamp = _value(point, "time_stamp", "timeStamp")
                        if value is not None and timestamp is not None:
                            samples.append(
                                MetricSample(
                                    tenant_id=self.tenant_id,
                                    resource_id=resource.id,
                                    metric_name=str(name),
                                    timestamp=_datetime(timestamp),
                                    value=float(value),
                                )
                            )
        return _filter_metrics(samples, start, end, metric_name)

    def page_activity_logs(
        self, filters: ActivityLogFilters, offset: int, limit: int
    ) -> tuple[list[ActivityEvent], int]:
        events = self.query_activity_logs(**filters.__dict__)
        return events[offset : offset + limit], len(events)

    def page_metrics(
        self, filters: MetricFilters, offset: int, limit: int
    ) -> tuple[list[MetricSample], int]:
        samples = self.query_metrics(**filters.__dict__)
        return samples[offset : offset + limit], len(samples)

    def _vm_parts(self, resource_id: int) -> tuple[str, str, Resource]:
        resource = self.get_resource(resource_id)
        if resource is None or resource.resource_type != "vm":
            raise ValueError(f"Azure virtual machine {resource_id} was not found")
        pieces = self._resource_ids[resource_id].split("/")
        group_index = next(i for i, part in enumerate(pieces) if part.lower() == "resourcegroups")
        vm_index = next(i for i, part in enumerate(pieces) if part.lower() == "virtualmachines")
        return pieces[group_index + 1], pieces[vm_index + 1], resource

    def start_vm(self, resource_id: int) -> Resource | None:
        group, name, resource = self._vm_parts(resource_id)
        self._compute.virtual_machines.begin_start(group, name).result()
        resource.state = "running"
        return resource

    def stop_vm(self, resource_id: int) -> Resource | None:
        group, name, resource = self._vm_parts(resource_id)
        self._compute.virtual_machines.begin_deallocate(group, name).result()
        resource.state = "deallocated"
        return resource

    def restart_vm(self, resource_id: int) -> Resource | None:
        group, name, resource = self._vm_parts(resource_id)
        self._compute.virtual_machines.begin_restart(group, name).result()
        return resource

    def add_tag(self, resource_id: int, key: str, value: str) -> Resource | None:
        resource = self.get_resource(resource_id)
        if resource is None:
            raise ValueError(f"Azure resource {resource_id} was not found")
        resource.tags[key] = value
        self._resources.resources.begin_update_by_id(
            self._resource_ids[resource_id],
            {"tags": resource.tags},
            api_version="2021-04-01",
        ).result()
        self._tag_cache[self._resource_ids[resource_id]] = resource.tags.copy()
        return resource

    def remove_tag(self, resource_id: int, key: str) -> Resource | None:
        resource = self.get_resource(resource_id)
        if resource is None:
            raise ValueError(f"Azure resource {resource_id} was not found")
        resource.tags.pop(key, None)
        self._resources.resources.begin_update_by_id(
            self._resource_ids[resource_id],
            {"tags": resource.tags},
            api_version="2021-04-01",
        ).result()
        self._tag_cache[self._resource_ids[resource_id]] = resource.tags.copy()
        return resource


class AwsAdapter(CloudAdapter):
    """AWS EC2, CloudWatch, and CloudTrail integration using the SDK default chain."""

    def __init__(
        self,
        session: Session,
        tenant_id: int,
        region: str,
        boto3_module: Any | None = None,
    ):
        if boto3_module is None:
            import boto3 as boto3_module

        self.session = session
        self.tenant_id = tenant_id
        self.region = region
        self._ec2 = boto3_module.client("ec2", region_name=region)
        self._cloudwatch = boto3_module.client("cloudwatch", region_name=region)
        self._cloudtrail = boto3_module.client("cloudtrail", region_name=region)
        self._resource_ids: dict[int, str] = {}
        self._account_id: int | None = None

    def _cloud_account_id(self) -> int:
        if self._account_id is None:
            self._account_id = self.session.scalar(
                select(CloudAccount.id).where(
                    CloudAccount.tenant_id == self.tenant_id,
                    CloudAccount.provider == Provider.aws,
                )
            ) or 0
        return self._account_id

    def _domain_resource(
        self,
        external_id: str,
        resource_type: str,
        state: str,
        tags: Any,
        region: str | None = None,
    ) -> Resource:
        resource_id = _stable_resource_id(external_id)
        self._resource_ids[resource_id] = external_id
        return Resource(
            id=resource_id,
            tenant_id=self.tenant_id,
            cloud_account_id=self._cloud_account_id(),
            provider=Provider.aws,
            resource_type=resource_type,
            region=region or self.region,
            state=state,
            tags=_tags_dict(tags),
            last_synced_at=datetime.now(UTC),
        )

    def list_resources(self) -> list[Resource]:
        resources = []
        for reservation in _aws_describe_all(
            self._ec2, "describe_instances", "Reservations"
        ):
            for instance in reservation.get("Instances", []):
                resources.append(
                    self._domain_resource(
                        instance["InstanceId"],
                        "ec2",
                        instance.get("State", {}).get("Name", "unknown"),
                        instance.get("Tags", []),
                    )
                )
        resources.extend(
            self._domain_resource(
                vpc["VpcId"], "vpc", vpc.get("State", "unknown"), vpc.get("Tags", [])
            )
            for vpc in _aws_describe_all(self._ec2, "describe_vpcs", "Vpcs")
        )
        resources.extend(
            self._domain_resource(
                volume["VolumeId"],
                "ebs",
                volume.get("State", "unknown"),
                volume.get("Tags", []),
            )
            for volume in _aws_describe_all(self._ec2, "describe_volumes", "Volumes")
        )
        resources.extend(
            self._domain_resource(
                region["RegionName"],
                "region",
                "available",
                [],
                region=region["RegionName"],
            )
            for region in _aws_describe_all(self._ec2, "describe_regions", "Regions")
        )
        return resources

    def get_resource(self, resource_id: int) -> Resource | None:
        return next((resource for resource in self.list_resources() if resource.id == resource_id), None)

    def query_activity_logs(
        self,
        resource_id: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        correlation_id: str | None = None,
        caller: str | None = None,
        operation: str | None = None,
    ) -> list[ActivityEvent]:
        resources = {resource.id: resource for resource in self.list_resources()}
        selected = resources.get(resource_id) if resource_id is not None else None
        if resource_id is not None and selected is None:
            return []
        kwargs: dict[str, Any] = {}
        if start is not None:
            kwargs["StartTime"] = _utc(start)
        if end is not None:
            kwargs["EndTime"] = _utc(end)
        records = []
        while True:
            page = self._cloudtrail.lookup_events(**kwargs)
            records.extend(page.get("Events", []))
            token = page.get("NextToken")
            if not token:
                break
            kwargs["NextToken"] = token
        events = []
        for record in records:
            external_id = _aws_event_resource_id(record)
            resource = next(
                (
                    candidate
                    for key, candidate in resources.items()
                    if self._resource_ids[key] == external_id
                ),
                None,
            )
            if resource is None or (selected is not None and resource.id != selected.id):
                continue
            event_name = record.get("EventName", "unknown")
            event_caller = record.get("Username", "unknown")
            event_time = _datetime(record.get("EventTime", datetime.now(UTC)))
            correlation = record.get("EventId", "")
            if correlation_id is not None and correlation != correlation_id:
                continue
            if caller is not None and event_caller != caller:
                continue
            if operation is not None and event_name != operation:
                continue
            try:
                payload = json.loads(record.get("CloudTrailEvent", "{}"))
            except (TypeError, json.JSONDecodeError):
                payload = {}
            events.append(
                ActivityEvent(
                    tenant_id=self.tenant_id,
                    resource_id=resource.id,
                    correlation_id=correlation,
                    caller=event_caller,
                    operation=event_name,
                    timestamp=event_time,
                    payload=payload,
                )
            )
        return _filter_events(events, start, end)

    def query_metrics(
        self,
        resource_id: int | None = None,
        metric_name: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[MetricSample]:
        resources = [
            resource
            for resource in self.list_resources()
            if resource.resource_type == "ec2"
            and (resource_id is None or resource.id == resource_id)
        ]
        if resource_id is not None and not resources:
            return []
        end = _utc(end or datetime.now(UTC))
        start = _utc(start or end - timedelta(hours=1))
        samples = []
        for resource in resources:
            name = metric_name or "CPUUtilization"
            response = self._cloudwatch.get_metric_statistics(
                Namespace="AWS/EC2",
                MetricName=name,
                Dimensions=[{"Name": "InstanceId", "Value": self._resource_ids[resource.id]}],
                StartTime=start,
                EndTime=end,
                Period=300,
                Statistics=["Average"],
            )
            samples.extend(
                MetricSample(
                    tenant_id=self.tenant_id,
                    resource_id=resource.id,
                    metric_name=name,
                    timestamp=_datetime(point["Timestamp"]),
                    value=float(point["Average"]),
                )
                for point in response.get("Datapoints", [])
                if "Average" in point and "Timestamp" in point
            )
        return _filter_metrics(samples, start, end, metric_name)

    def page_activity_logs(
        self, filters: ActivityLogFilters, offset: int, limit: int
    ) -> tuple[list[ActivityEvent], int]:
        events = self.query_activity_logs(**filters.__dict__)
        return events[offset : offset + limit], len(events)

    def page_metrics(
        self, filters: MetricFilters, offset: int, limit: int
    ) -> tuple[list[MetricSample], int]:
        samples = self.query_metrics(**filters.__dict__)
        return samples[offset : offset + limit], len(samples)

    def _instance_id(self, resource_id: int) -> tuple[str, Resource]:
        resource = self.get_resource(resource_id)
        if resource is None or resource.resource_type != "ec2":
            raise ValueError(f"AWS EC2 instance {resource_id} was not found")
        return self._resource_ids[resource_id], resource

    def start_vm(self, resource_id: int) -> Resource | None:
        instance_id, resource = self._instance_id(resource_id)
        self._ec2.start_instances(InstanceIds=[instance_id])
        resource.state = "pending"
        return resource

    def stop_vm(self, resource_id: int) -> Resource | None:
        instance_id, resource = self._instance_id(resource_id)
        self._ec2.stop_instances(InstanceIds=[instance_id])
        resource.state = "stopping"
        return resource

    def restart_vm(self, resource_id: int) -> Resource | None:
        instance_id, resource = self._instance_id(resource_id)
        self._ec2.reboot_instances(InstanceIds=[instance_id])
        return resource

    def add_tag(self, resource_id: int, key: str, value: str) -> Resource | None:
        resource = self.get_resource(resource_id)
        if resource is None:
            raise ValueError(f"AWS resource {resource_id} was not found")
        self._ec2.create_tags(
            Resources=[self._resource_ids[resource_id]], Tags=[{"Key": key, "Value": value}]
        )
        resource.tags[key] = value
        return resource

    def remove_tag(self, resource_id: int, key: str) -> Resource | None:
        resource = self.get_resource(resource_id)
        if resource is None:
            raise ValueError(f"AWS resource {resource_id} was not found")
        self._ec2.delete_tags(
            Resources=[self._resource_ids[resource_id]], Tags=[{"Key": key}]
        )
        resource.tags.pop(key, None)
        return resource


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

    def _mutate_resource(self, resource_id: int, action: str) -> Resource | None:
        resource = self.get_resource(resource_id)
        if resource is None:
            return None
        if action in {"start", "stop", "restart"} and resource.resource_type not in {
            "vm",
            "ec2",
        }:
            raise ValueError("Only virtual machine resources can be started or stopped")
        if action == "start":
            resource.state = "running"
        elif action == "stop":
            resource.state = "stopped"
        elif action == "restart":
            resource.state = "running"
        self.session.flush()
        return resource

    def start_vm(self, resource_id: int) -> Resource | None:
        return self._mutate_resource(resource_id, "start")

    def stop_vm(self, resource_id: int) -> Resource | None:
        return self._mutate_resource(resource_id, "stop")

    def restart_vm(self, resource_id: int) -> Resource | None:
        return self._mutate_resource(resource_id, "restart")

    def add_tag(self, resource_id: int, key: str, value: str) -> Resource | None:
        resource = self.get_resource(resource_id)
        if resource is None:
            return None
        resource.tags = {**(resource.tags or {}), key: value}
        self.session.flush()
        return resource

    def remove_tag(self, resource_id: int, key: str) -> Resource | None:
        resource = self.get_resource(resource_id)
        if resource is None:
            return None
        resource.tags = {tag: value for tag, value in (resource.tags or {}).items() if tag != key}
        self.session.flush()
        return resource


def get_cloud_adapter(
    provider: Provider | str | None,
    session: Session,
    tenant_id: int,
    settings: Settings | None = None,
) -> CloudAdapter:
    settings = settings or get_settings()
    if settings.cloud_provider == "simulation":
        return SimulatedCloudAdapter(session, tenant_id, provider)
    selected_provider = Provider(settings.cloud_provider)
    if provider is not None and Provider(provider) != selected_provider:
        raise ValueError(f"Configured cloud provider is {selected_provider.value}")
    if selected_provider == Provider.azure:
        if not settings.azure_subscription_id:
            raise ValueError("AZURE_SUBSCRIPTION_ID is required for Azure")
        return AzureAdapter(session, tenant_id, settings.azure_subscription_id)
    if not settings.aws_region:
        raise ValueError("AWS_REGION is required for AWS")
    return AwsAdapter(session, tenant_id, settings.aws_region)


def _stable_resource_id(external_id: str) -> int:
    return int.from_bytes(sha256(external_id.encode()).digest()[:7], "big") or 1


def _value(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            return getattr(obj, name)
    return default


def _nested_value(obj: Any, name: str, child: str) -> Any:
    return _value(_value(obj, name, default={}), child)


def _tags_dict(tags: Any) -> dict[str, str]:
    if isinstance(tags, dict):
        return {str(key): str(value) for key, value in tags.items()}
    return {
        str(_value(tag, "key", "Key")): str(_value(tag, "value", "Value"))
        for tag in tags or []
        if _value(tag, "key", "Key") is not None
    }


def _datetime(value: Any) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime):
        raise TypeError(f"Unsupported cloud timestamp: {value!r}")
    return _utc(value)


def _azure_time_filter(start: datetime | None, end: datetime | None) -> str:
    clauses = []
    if start is not None:
        clauses.append(f"eventTimestamp ge '{_utc(start).isoformat()}'")
    if end is not None:
        clauses.append(f"eventTimestamp le '{_utc(end).isoformat()}'")
    return " and ".join(clauses) or "eventTimestamp ge '1970-01-01T00:00:00+00:00'"


def _filter_events(
    events: list[ActivityEvent], start: datetime | None, end: datetime | None
) -> list[ActivityEvent]:
    events = [
        event
        for event in events
        if (start is None or event.timestamp >= _utc(start))
        and (end is None or event.timestamp <= _utc(end))
    ]
    return sorted(events, key=lambda event: (event.timestamp, event.correlation_id))


def _filter_metrics(
    samples: list[MetricSample],
    start: datetime | None,
    end: datetime | None,
    metric_name: str | None,
) -> list[MetricSample]:
    samples = [
        sample
        for sample in samples
        if (start is None or sample.timestamp >= _utc(start))
        and (end is None or sample.timestamp <= _utc(end))
        and (metric_name is None or sample.metric_name == metric_name)
    ]
    return sorted(samples, key=lambda sample: (sample.timestamp, sample.metric_name))


def _aws_event_resource_id(record: dict[str, Any]) -> str | None:
    for resource in record.get("Resources", []):
        name = resource.get("ResourceName")
        if name:
            return _resource_name(name)
    try:
        cloud_event = json.loads(record.get("CloudTrailEvent", "{}"))
    except (TypeError, json.JSONDecodeError):
        return None
    for resource in cloud_event.get("resources", []):
        name = resource.get("ARN") or resource.get("resourceName")
        if name:
            return _resource_name(name)
    return None


def _aws_describe_all(client: Any, operation: str, result_key: str) -> list[dict[str, Any]]:
    describe = getattr(client, operation)
    kwargs: dict[str, Any] = {}
    results = []
    while True:
        page = describe(**kwargs)
        results.extend(page.get(result_key, []))
        token = page.get("NextToken")
        if not token:
            return results
        kwargs["NextToken"] = token


def _resource_name(value: str) -> str:
    return value.rsplit("/", maxsplit=1)[-1]


def _azure_vm_state(vm: Any) -> str | None:
    instance_view = _value(vm, "instance_view", "instanceView")
    for status in _value(instance_view, "statuses", default=[]) or []:
        code = _value(status, "code", default="")
        if str(code).lower().startswith("powerstate/"):
            return str(code).split("/", maxsplit=1)[1].lower()
    return _value(vm, "provisioning_state", "provisioningState")
