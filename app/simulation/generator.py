import random
from datetime import UTC, datetime, timedelta

REFERENCE_TIME = datetime(2025, 1, 1, 5, 0, tzinfo=UTC)
DEALLOCATION_TIME = REFERENCE_TIME - timedelta(minutes=30)
RESOURCE_TYPES = {
    "azure": ("vm", "resource_group", "subscription", "vnet", "managed_disk"),
    "aws": ("ec2", "vpc", "ebs", "region"),
}
SCENARIOS = (
    ("CPU saturation", "cpu.alert", "vm", "ec2"),
    ("Storage exhaustion", "storage.alert", "managed_disk", "ebs"),
    ("Network connectivity failure", "network.alert", "vnet", "vpc"),
    ("Unauthorized configuration change", "configuration.write", "vm", "ec2"),
    ("Cloud cost anomaly", "cost.alert", "subscription", "region"),
)


def generate(seed: int) -> dict[str, list[dict]]:
    """Generate a JSON-serializable synthetic dataset without accessing the database."""
    rng = random.Random(seed)
    data = {
        name: []
        for name in (
            "tenants",
            "cloud_accounts",
            "resources",
            "activity_events",
            "metric_samples",
            "incidents",
            "incident_resources",
        )
    }

    def add(table: str, **fields):
        row = {"id": len(data[table]) + 1, **fields}
        data[table].append(row)
        return row

    def stamp(value: datetime) -> str:
        return value.isoformat()

    for tenant_id in (1, 2):
        add("tenants", name=f"Synthetic tenant {tenant_id}")
        for provider, types in RESOURCE_TYPES.items():
            account = add("cloud_accounts", tenant_id=tenant_id, provider=provider)
            for index in range(50):
                add(
                    "resources",
                    tenant_id=tenant_id,
                    cloud_account_id=account["id"],
                    provider=provider,
                    resource_type=types[index % len(types)],
                    region=rng.choice(("region-a", "region-b", "region-c")),
                    state=rng.choice(("running", "stopped")),
                    tags={
                        "synthetic": "true",
                        "name": f"synthetic-{provider}-{tenant_id}-{index}",
                    },
                    last_synced_at=stamp(REFERENCE_TIME),
                )

    vm = data["resources"][0]
    vm["state"] = "deallocated"

    def event(resource, operation, when, correlation, caller, **payload):
        add(
            "activity_events",
            tenant_id=resource["tenant_id"],
            resource_id=resource["id"],
            correlation_id=correlation,
            caller=caller,
            operation=operation,
            timestamp=stamp(when),
            payload={"synthetic": True, **payload},
        )

    def incident(resource, summary, when):
        row = add(
            "incidents",
            tenant_id=resource["tenant_id"],
            severity=rng.choice(("medium", "high")),
            status="open",
            detected_at=stamp(when),
            summary=f"Synthetic: {summary}",
        )
        data["incident_resources"].append(
            {
                "tenant_id": resource["tenant_id"],
                "incident_id": row["id"],
                "resource_id": resource["id"],
            }
        )

    correlation = f"synthetic-deallocate-{rng.getrandbits(64):016x}"
    caller = "synthetic-operator@example.invalid"
    event(
        vm,
        "Microsoft.Compute/virtualMachines/deallocate/action",
        DEALLOCATION_TIME,
        correlation,
        caller,
        status="started",
        message="Synthetic deallocation request accepted",
    )
    event(
        vm,
        "Microsoft.Compute/virtualMachines/deallocate/action",
        DEALLOCATION_TIME + timedelta(minutes=1),
        correlation,
        caller,
        status="succeeded",
        message="Synthetic deallocation completed",
    )
    incident(vm, "Azure VM unexpectedly deallocated at 04:30 UTC", DEALLOCATION_TIME)

    for index in range(29):
        summary, operation, azure_type, aws_type = SCENARIOS[index % len(SCENARIOS)]
        provider = ("azure", "aws")[index % 2]
        resource_type = azure_type if provider == "azure" else aws_type
        candidates = [
            resource
            for resource in data["resources"]
            if resource["provider"] == provider
            and resource["resource_type"] == resource_type
        ]
        resource = rng.choice(candidates)
        when = REFERENCE_TIME - timedelta(days=index + 1)
        event(
            resource,
            operation,
            when,
            f"synthetic-incident-{index}",
            caller,
            status="detected",
        )
        incident(resource, summary, when)

    while len(data["activity_events"]) < 1000:
        resource = rng.choice(data["resources"])
        event(
            resource,
            rng.choice(("read", "update", "health.check")),
            REFERENCE_TIME - timedelta(minutes=rng.randrange(90 * 24 * 60)),
            f"synthetic-event-{len(data['activity_events']) + 1}",
            "synthetic-service@example.invalid",
            status="succeeded",
        )

    for resource in data["resources"]:
        if resource["resource_type"] not in ("vm", "ec2"):
            continue
        for day in range(90):
            when = REFERENCE_TIME.replace(hour=4, minute=0) - timedelta(days=89 - day)
            add(
                "metric_samples",
                tenant_id=resource["tenant_id"],
                resource_id=resource["id"],
                metric_name="cpu_percent",
                timestamp=stamp(when),
                value=round(rng.uniform(5, 95), 2),
            )
    for offset, value in ((-5, 35.0), (5, 0.0)):
        add(
            "metric_samples",
            tenant_id=vm["tenant_id"],
            resource_id=vm["id"],
            metric_name="cpu_percent",
            timestamp=stamp(DEALLOCATION_TIME + timedelta(minutes=offset)),
            value=value,
        )
    return data
