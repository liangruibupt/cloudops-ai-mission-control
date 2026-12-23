import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import azure.identity
import azure.mgmt.compute
import azure.mgmt.monitor
import azure.mgmt.network
import azure.mgmt.resource
import azure.mgmt.resource.resources
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.cloud import adapters
from app.core.config import Settings
from app.persistence.base import Base
from app.persistence.models import CloudAccount, Provider, Tenant


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                Tenant(id=1, name="Test"),
                CloudAccount(id=1, tenant_id=1, provider=Provider.azure),
                CloudAccount(id=2, tenant_id=1, provider=Provider.aws),
            ]
        )
        session.commit()
        yield session
    engine.dispose()


def _azure_clients(monkeypatch, resource, compute, network, monitor):
    credential = object()
    credential_factory = Mock(return_value=credential)
    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", credential_factory)
    monkeypatch.setattr(
        azure.mgmt.resource.resources,
        "ResourceManagementClient",
        Mock(return_value=resource),
    )
    monkeypatch.setattr(
        azure.mgmt.compute, "ComputeManagementClient", Mock(return_value=compute)
    )
    monkeypatch.setattr(
        azure.mgmt.network, "NetworkManagementClient", Mock(return_value=network)
    )
    monkeypatch.setattr(
        azure.mgmt.monitor, "MonitorManagementClient", Mock(return_value=monitor)
    )
    return credential_factory


def test_azure_maps_inventory_telemetry_and_approved_operations(session, monkeypatch):
    vm_external_id = (
        "/subscriptions/sub/resourceGroups/group/providers/Microsoft.Compute/"
        "virtualMachines/instance"
    )
    vm = SimpleNamespace(
        id=vm_external_id,
        name="instance",
        location="eastus",
        provisioning_state="Succeeded",
        instance_view=SimpleNamespace(
            statuses=[SimpleNamespace(code="PowerState/running")]
        ),
        tags={"owner": "ops"},
    )
    resource = SimpleNamespace(
        resource_groups=SimpleNamespace(
            list=Mock(
                return_value=[
                    SimpleNamespace(
                        id="/subscriptions/sub/resourceGroups/group",
                        name="group",
                        location="eastus",
                        tags={},
                    )
                ]
            )
        ),
        resources=SimpleNamespace(begin_update_by_id=Mock(return_value=Mock(result=Mock()))),
    )
    compute = SimpleNamespace(
        virtual_machines=SimpleNamespace(
            list_all=Mock(return_value=[vm]),
            begin_start=Mock(return_value=Mock(result=Mock())),
            begin_deallocate=Mock(return_value=Mock(result=Mock())),
            begin_restart=Mock(return_value=Mock(result=Mock())),
        ),
        disks=SimpleNamespace(list=Mock(return_value=[])),
    )
    network = SimpleNamespace(
        virtual_networks=SimpleNamespace(
            list_all=Mock(
                return_value=[
                    SimpleNamespace(
                        id="/subscriptions/sub/resourceGroups/group/providers/"
                        "Microsoft.Network/virtualNetworks/network",
                        name="network",
                        location="eastus",
                        provisioning_state="Succeeded",
                        tags={"managed": "true"},
                    )
                ]
            )
        )
    )
    compute.disks.list.return_value = [
        SimpleNamespace(
            id="/subscriptions/sub/resourceGroups/group/providers/"
            "Microsoft.Compute/disks/disk",
            name="disk",
            location="eastus",
            disk_state="Attached",
            tags={},
        )
    ]
    timestamp = datetime(2026, 1, 1, tzinfo=UTC)
    monitor = SimpleNamespace(
        activity_logs=SimpleNamespace(
            list=Mock(
                return_value=[
                    SimpleNamespace(
                        resource_id=vm_external_id,
                        operation_name=SimpleNamespace(value="start"),
                        event_timestamp=timestamp,
                        caller="operator",
                        correlation_id="correlation",
                        status=SimpleNamespace(value="Succeeded"),
                    )
                ]
            )
        ),
        metrics=SimpleNamespace(
            list=Mock(
                return_value=SimpleNamespace(
                    value=[
                        SimpleNamespace(
                            name=SimpleNamespace(value="Percentage CPU"),
                            timeseries=[
                                SimpleNamespace(
                                    data=[
                                        SimpleNamespace(
                                            time_stamp=timestamp, average=23.5
                                        )
                                    ]
                                )
                            ],
                        )
                    ]
                )
            )
        ),
    )
    credential_factory = _azure_clients(
        monkeypatch, resource, compute, network, monitor
    )
    adapter = adapters.AzureAdapter(session, 1, "sub")

    resources = adapter.list_resources()
    vm_resource = next(item for item in resources if item.resource_type == "vm")
    assert vm_resource.provider == Provider.azure
    assert vm_resource.cloud_account_id == 1
    assert vm_resource.state == "running"
    assert vm_resource.tags == {"owner": "ops"}
    assert {item.resource_type for item in resources} >= {
        "subscription",
        "resource_group",
        "vm",
        "vnet",
        "managed_disk",
    }
    assert adapter.get_resource(vm_resource.id).id == vm_resource.id

    events = adapter.query_activity_logs(
        resource_id=vm_resource.id, start=timestamp, end=timestamp
    )
    assert len(events) == 1
    assert events[0].caller == "operator"
    assert events[0].operation == "start"
    assert events[0].payload["status"] == "Succeeded"
    assert adapter.query_metrics(vm_resource.id, start=timestamp, end=timestamp)[0].value == 23.5
    assert adapter.page_activity_logs(
        adapters.ActivityLogFilters(resource_id=vm_resource.id), 0, 1
    )[1] == 1

    adapter.start_vm(vm_resource.id)
    adapter.stop_vm(vm_resource.id)
    adapter.restart_vm(vm_resource.id)
    adapter.add_tag(vm_resource.id, "team", "platform")
    adapter.remove_tag(vm_resource.id, "owner")
    compute.virtual_machines.begin_start.assert_called_with("group", "instance")
    compute.virtual_machines.begin_deallocate.assert_called_with("group", "instance")
    compute.virtual_machines.begin_restart.assert_called_with("group", "instance")
    resource.resources.begin_update_by_id.assert_any_call(
        vm_external_id,
        {"tags": {"owner": "ops", "team": "platform"}},
        api_version="2021-04-01",
    )
    resource.resources.begin_update_by_id.assert_any_call(
        vm_external_id,
        {"tags": {"team": "platform"}},
        api_version="2021-04-01",
    )
    compute.virtual_machines.list_all.assert_called_with(expand="instanceView")
    credential_factory.assert_called_once_with()


def test_aws_maps_inventory_telemetry_mutations_and_uses_default_credentials(session):
    ec2 = Mock()
    ec2.describe_instances.return_value = {
        "Reservations": [
            {
                "Instances": [
                    {
                        "InstanceId": "i-123",
                        "State": {"Name": "running"},
                        "Tags": [{"Key": "owner", "Value": "ops"}],
                    }
                ]
            }
        ]
    }
    ec2.describe_vpcs.return_value = {"Vpcs": [{"VpcId": "vpc-123", "State": "available"}]}
    ec2.describe_volumes.return_value = {
        "Volumes": [{"VolumeId": "vol-123", "State": "in-use"}]
    }
    ec2.describe_regions.return_value = {"Regions": [{"RegionName": "eu-west-1"}]}
    cloudwatch = Mock()
    timestamp = datetime(2026, 1, 1, tzinfo=UTC)
    cloudwatch.get_metric_statistics.return_value = {
        "Datapoints": [{"Timestamp": timestamp, "Average": 19.5}]
    }
    cloudtrail = Mock()
    cloudtrail.lookup_events.return_value = {
        "Events": [
            {
                "Resources": [{"ResourceName": "i-123"}],
                "EventName": "StartInstances",
                "EventTime": timestamp,
                "Username": "operator",
                "EventId": "event-123",
                "CloudTrailEvent": json.dumps({"source": "ec2"}),
            }
        ]
    }
    clients = {"ec2": ec2, "cloudwatch": cloudwatch, "cloudtrail": cloudtrail}
    boto3 = SimpleNamespace(
        client=Mock(side_effect=lambda service, **kwargs: clients[service])
    )
    adapter = adapters.AwsAdapter(session, 1, "us-east-1", boto3_module=boto3)
    resources = adapter.list_resources()
    instance = next(item for item in resources if item.resource_type == "ec2")
    assert instance.provider == Provider.aws
    assert instance.cloud_account_id == 2
    assert instance.tags == {"owner": "ops"}
    assert {item.resource_type for item in resources} == {"ec2", "vpc", "ebs", "region"}
    region_resource = next(item for item in resources if item.resource_type == "region")
    assert region_resource.region == "eu-west-1"

    events = adapter.query_activity_logs(
        instance.id, start=timestamp, end=timestamp, operation="StartInstances"
    )
    assert len(events) == 1
    assert events[0].payload == {"source": "ec2"}
    metrics = adapter.query_metrics(instance.id, start=timestamp, end=timestamp)
    assert metrics[0].value == 19.5

    adapter.start_vm(instance.id)
    adapter.stop_vm(instance.id)
    adapter.restart_vm(instance.id)
    adapter.add_tag(instance.id, "team", "platform")
    adapter.remove_tag(instance.id, "owner")
    ec2.start_instances.assert_called_once_with(InstanceIds=["i-123"])
    ec2.stop_instances.assert_called_once_with(InstanceIds=["i-123"])
    ec2.reboot_instances.assert_called_once_with(InstanceIds=["i-123"])
    ec2.create_tags.assert_called_once()
    ec2.delete_tags.assert_called_once()
    assert all(
        call.kwargs == {"region_name": "us-east-1"}
        for call in boto3.client.call_args_list
    )


def test_cloud_provider_config_selects_real_adapters_and_exposes_no_static_keys(
    session, monkeypatch
):
    azure = object()
    aws = object()
    monkeypatch.setattr(adapters, "AzureAdapter", Mock(return_value=azure))
    monkeypatch.setattr(adapters, "AwsAdapter", Mock(return_value=aws))

    assert isinstance(
        adapters.get_cloud_adapter(
            "azure", session, 1, Settings(cloud_provider="simulation")
        ),
        adapters.SimulatedCloudAdapter,
    )
    assert (
        adapters.get_cloud_adapter(
            None,
            session,
            1,
            Settings(cloud_provider="azure", azure_subscription_id="sub"),
        )
        is azure
    )
    assert (
        adapters.get_cloud_adapter(
            None, session, 1, Settings(cloud_provider="aws", aws_region="us-east-1")
        )
        is aws
    )
    assert not {
        "azure_client_secret",
        "azure_client_id",
        "aws_access_key_id",
        "aws_secret_access_key",
    }.intersection(Settings.model_fields)
    with pytest.raises(ValueError):
        Settings(aws_access_key_id="not-a-real-key")
