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
            "resource_relationships",
            "cost_records",
            "activity_events",
            "metric_samples",
            "incidents",
            "incident_resources",
            "incident_events",
            "investigation_notes",
            "evidence_items",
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
                    region=("region-a", "region-b", "region-c")[
                        (index // len(types)) % 3
                    ],
                    state=rng.choice(("running", "stopped")),
                    tags={
                        "synthetic": "true",
                        "name": f"synthetic-{provider}-{tenant_id}-{index}",
                    },
                    last_synced_at=stamp(REFERENCE_TIME),
                )

    related_types = {
        "vm": ("managed_disk", "vnet", "resource_group", "subscription"),
        "ec2": ("ebs", "vpc", "region"),
    }
    for resource in data["resources"]:
        for related_type in related_types.get(resource["resource_type"], ()):
            candidates = [
                candidate
                for candidate in data["resources"]
                if candidate["cloud_account_id"] == resource["cloud_account_id"]
                and candidate["resource_type"] == related_type
                and candidate["region"] == resource["region"]
            ]
            related = candidates[resource["id"] % len(candidates)]
            data["resource_relationships"].append(
                {
                    "tenant_id": resource["tenant_id"],
                    "resource_id": resource["id"],
                    "related_resource_id": related["id"],
                    "relationship_type": (
                        "attached" if related_type in ("managed_disk", "ebs") else "member"
                    ),
                }
            )

    vm = data["resources"][0]
    vm["state"] = "deallocated"

    def event(resource, operation, when, correlation, caller, **payload):
        return add(
            "activity_events",
            tenant_id=resource["tenant_id"],
            resource_id=resource["id"],
            correlation_id=correlation,
            caller=caller,
            operation=operation,
            timestamp=stamp(when),
            payload={"synthetic": True, **payload},
        )

    def incident(resource, summary, when, events):
        row = add(
            "incidents",
            tenant_id=resource["tenant_id"],
            severity=rng.choice(("medium", "high")),
            status="open",
            detected_at=stamp(when),
            summary=f"Synthetic: {summary}",
            is_synthetic=True,
        )
        data["incident_resources"].append(
            {
                "tenant_id": resource["tenant_id"],
                "incident_id": row["id"],
                "resource_id": resource["id"],
            }
        )
        for item in events:
            data["incident_events"].append(
                {"tenant_id": resource["tenant_id"], "incident_id": row["id"],
                 "event_id": item["id"]}
            )
            add(
                "evidence_items",
                tenant_id=resource["tenant_id"],
                incident_id=row["id"],
                kind="observation",
                activity_event_id=item["id"],
                metric_sample_id=None,
                description=f"Activity: {item['operation']} ({item['payload']['status']})",
            )
        return row

    correlation = f"synthetic-deallocate-{rng.getrandbits(64):016x}"
    caller = "synthetic-operator@example.invalid"
    started = event(
        vm,
        "Microsoft.Compute/virtualMachines/deallocate/action",
        DEALLOCATION_TIME,
        correlation,
        caller,
        status="started",
        message="Synthetic deallocation request accepted",
    )
    completed = event(
        vm,
        "Microsoft.Compute/virtualMachines/deallocate/action",
        DEALLOCATION_TIME + timedelta(minutes=1),
        correlation,
        caller,
        status="succeeded",
        message="Synthetic deallocation completed",
    )
    deallocation = incident(
        vm, "Azure VM unexpectedly deallocated at 04:30 UTC", DEALLOCATION_TIME,
        [started, completed],
    )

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
        detected = event(
            resource,
            operation,
            when,
            f"synthetic-incident-{index}",
            caller,
            status="detected",
        )
        incident(resource, summary, when, [detected])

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

    compute = [
        resource
        for resource in data["resources"]
        if resource["resource_type"] in ("vm", "ec2")
    ]
    for index, resource in enumerate(compute):
        for day in range(90):
            when = REFERENCE_TIME.replace(hour=4, minute=0) - timedelta(days=89 - day)
            add(
                "metric_samples",
                tenant_id=resource["tenant_id"],
                resource_id=resource["id"],
                metric_name="cpu_percent",
                timestamp=stamp(when),
                value=round(rng.uniform(0.5, 3) if index % 8 == 1 else rng.uniform(5, 95), 2),
            )
    for offset, value in ((-5, 35.0), (5, 0.0)):
        sample = add(
            "metric_samples",
            tenant_id=vm["tenant_id"],
            resource_id=vm["id"],
            metric_name="cpu_percent",
            timestamp=stamp(DEALLOCATION_TIME + timedelta(minutes=offset)),
            value=value,
        )
        add(
            "evidence_items",
            tenant_id=vm["tenant_id"],
            incident_id=deallocation["id"],
            kind="metric",
            activity_event_id=None,
            metric_sample_id=sample["id"],
            description="CPU utilization around deallocation",
        )

    groups = {
        link["resource_id"]: link["related_resource_id"]
        for link in data["resource_relationships"]
        if data["resources"][link["related_resource_id"] - 1]["resource_type"]
        == "resource_group"
    }
    first_compute = {
        next(resource["id"] for resource in compute if resource["cloud_account_id"] == account["id"])
        for account in data["cloud_accounts"]
    }
    for resource in data["resources"]:
        daily_cents = rng.randrange(100, 2001)
        for day in range(90):
            cents = daily_cents * (8 if resource["id"] in first_compute and day == 70 else 1)
            add(
                "cost_records",
                tenant_id=resource["tenant_id"],
                resource_id=resource["id"],
                cloud_account_id=resource["cloud_account_id"],
                resource_group_id=groups.get(resource["id"]),
                provider=resource["provider"],
                date=(REFERENCE_TIME.date() - timedelta(days=89 - day)).isoformat(),
                amount=f"{cents // 100}.{cents % 100:02d}",
                currency="USD",
                is_simulated=True,
            )
    return data
