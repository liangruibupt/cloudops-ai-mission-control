import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, func, select, text

from app.persistence.models import (
    ActivityEvent,
    CostRecord,
    EvidenceItem,
    Incident,
    IncidentEvent,
    MetricSample,
    Resource,
    ResourceRelationship,
    Tenant,
    User,
)
from app.simulation import generate

ROOT = Path(__file__).resolve().parents[1]


def test_generate_is_deterministic_and_covers_inventory():
    dataset = generate(42)
    serialized = json.dumps(dataset, sort_keys=True)
    assert serialized == json.dumps(generate(42), sort_keys=True)
    assert serialized != json.dumps(generate(43), sort_keys=True)
    assert len(dataset["tenants"]) >= 2
    assert Counter(resource["provider"] for resource in dataset["resources"]) == {
        "azure": 100,
        "aws": 100,
    }
    assert {resource["resource_type"] for resource in dataset["resources"]} == {
        "vm",
        "resource_group",
        "subscription",
        "vnet",
        "managed_disk",
        "ec2",
        "vpc",
        "ebs",
        "region",
    }
    assert all(
        resource["tags"]["synthetic"] == "true" for resource in dataset["resources"]
    )
    assert len(dataset["incidents"]) >= 30
    assert all(incident["is_synthetic"] for incident in dataset["incidents"])
    assert all(
        any(name in incident["summary"] for incident in dataset["incidents"])
        for name in (
            "CPU saturation", "Storage exhaustion", "Network connectivity failure",
            "Unauthorized configuration change", "Cloud cost anomaly",
        )
    )
    incidents = {incident["id"]: incident for incident in dataset["incidents"]}
    events = {event["id"]: event for event in dataset["activity_events"]}
    assert {link["incident_id"] for link in dataset["incident_events"]} == set(incidents)
    assert all(
        link["tenant_id"] == incidents[link["incident_id"]]["tenant_id"]
        == events[link["event_id"]]["tenant_id"]
        for link in dataset["incident_events"]
    )
    assert len(dataset["activity_events"]) >= 1000
    compute = {
        resource["id"]
        for resource in dataset["resources"]
        if resource["resource_type"] in ("vm", "ec2")
    }
    samples = Counter(sample["resource_id"] for sample in dataset["metric_samples"])
    assert all(samples[resource_id] >= 90 for resource_id in compute)
    for resource_id in compute:
        timestamps = [
            datetime.fromisoformat(sample["timestamp"])
            for sample in dataset["metric_samples"]
            if sample["resource_id"] == resource_id
        ]
        assert max(timestamps) - min(timestamps) >= timedelta(days=89)


def test_deallocation_scenario_has_correlated_evidence():
    data = generate(42)
    event = next(
        event
        for event in data["activity_events"]
        if event["operation"].endswith("/deallocate/action")
    )
    resource = next(
        resource
        for resource in data["resources"]
        if resource["id"] == event["resource_id"]
    )
    assert (resource["provider"], resource["resource_type"], resource["state"]) == (
        "azure",
        "vm",
        "deallocated",
    )
    when = datetime.fromisoformat(event["timestamp"])
    assert (when.hour, when.minute) == (4, 30)
    assert event["caller"] and event["correlation_id"] and event["payload"]["synthetic"]
    related = [
        item
        for item in data["activity_events"]
        if item["correlation_id"] == event["correlation_id"]
    ]
    assert len(related) >= 2
    assert all(
        item["resource_id"] == resource["id"] and item["caller"] == event["caller"]
        for item in related
    )
    incident_ids = {
        link["incident_id"]
        for link in data["incident_resources"]
        if link["resource_id"] == resource["id"]
    }
    incident = next(
        incident for incident in data["incidents"]
        if "04:30" in incident["summary"] and incident["id"] in incident_ids
    )
    assert incident["is_synthetic"]
    links = [link for link in data["incident_events"] if link["incident_id"] == incident["id"]]
    assert {link["event_id"] for link in links} == {item["id"] for item in related}
    assert all(link["tenant_id"] == incident["tenant_id"] for link in links)
    evidence = [item for item in data["evidence_items"] if item["incident_id"] == incident["id"]]
    assert all(item["tenant_id"] == incident["tenant_id"] for item in evidence)
    assert {item["activity_event_id"] for item in evidence if item["kind"] == "observation"} == {
        item["id"] for item in related
    }
    samples = {
        sample["id"]: sample for sample in data["metric_samples"]
        if sample["id"] in {
            item["metric_sample_id"] for item in evidence if item["kind"] == "metric"
        }
    }
    assert {
        (datetime.fromisoformat(sample["timestamp"]) - when, sample["value"])
        for sample in samples.values()
        if sample["resource_id"] == resource["id"] and sample["tenant_id"] == incident["tenant_id"]
    } == {(timedelta(minutes=-5), 35.0), (timedelta(minutes=5), 0.0)}
    timestamps = [
        datetime.fromisoformat(sample["timestamp"])
        for sample in data["metric_samples"]
        if sample["resource_id"] == resource["id"]
    ]
    assert any(
        when - timedelta(minutes=10) <= timestamp < when for timestamp in timestamps
    )
    assert any(
        when < timestamp <= when + timedelta(minutes=10) for timestamp in timestamps
    )


def test_generated_relationships_costs_and_idle_resources():
    data = generate(42)
    resources = {resource["id"]: resource for resource in data["resources"]}
    links = data["resource_relationships"]
    expected_types = {
        "vm": {"managed_disk", "vnet", "resource_group", "subscription"},
        "ec2": {"ebs", "vpc", "region"},
    }
    for resource in resources.values():
        if resource["resource_type"] not in expected_types:
            continue
        related = [
            resources[link["related_resource_id"]]
            for link in links if link["resource_id"] == resource["id"]
        ]
        assert {item["resource_type"] for item in related} == expected_types[resource["resource_type"]]
        assert all(
            (item["tenant_id"], item["cloud_account_id"], item["region"])
            == (resource["tenant_id"], resource["cloud_account_id"], resource["region"])
            for item in related
        )

    costs = data["cost_records"]
    assert len(costs) == 90 * len(resources)
    costs_by_resource = defaultdict(list)
    for row in costs:
        costs_by_resource[row["resource_id"]].append(row)
    for resource in resources.values():
        rows = costs_by_resource[resource["id"]]
        dates = {datetime.fromisoformat(row["date"]) for row in rows}
        assert len(dates) == 90
        assert max(dates) - min(dates) == timedelta(days=89)
        assert all(
            (row["tenant_id"], row["cloud_account_id"], row["provider"])
            == (resource["tenant_id"], resource["cloud_account_id"], resource["provider"])
            and row["currency"] == "USD" and row["is_simulated"]
            for row in rows
        )
    assert {
        row["tenant_id"] for row in costs
        if float(row["amount"]) > 7 * float(costs_by_resource[row["resource_id"]][0]["amount"])
    } == {1, 2}
    idle_ids = {
        resource_id for resource_id in resources
        if len([
            sample for sample in data["metric_samples"]
            if sample["resource_id"] == resource_id and sample["value"] < 5
        ]) >= 90
    }
    assert {resources[resource_id]["tenant_id"] for resource_id in idle_ids} == {1, 2}


def test_cli_seeds_sqlite_and_reset_is_explicit(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'simulation.db'}"
    env = {**os.environ, "DATABASE_URL": database_url}

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "app.simulation", "seed", "--seed", "42", *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    result = run("--if-empty")
    assert result.returncode == 0, result.stderr
    migration = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(ROOT / "alembic.ini"),
            "upgrade",
            "head",
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert migration.returncode == 0, migration.stderr
    engine = create_engine(database_url)
    with engine.begin() as connection:
        assert connection.scalar(select(func.count()).select_from(Tenant)) == 2
        assert connection.scalar(select(func.count()).select_from(Resource)) == 200
        assert connection.scalar(select(func.count()).select_from(CostRecord)) == 18000
        assert connection.scalar(select(func.count()).select_from(ResourceRelationship)) > 0
        saved_costs = connection.execute(
            select(CostRecord.__table__).order_by(CostRecord.id)
        ).all()
        saved_links = connection.execute(
            select(ResourceRelationship.__table__).order_by(
                ResourceRelationship.resource_id, ResourceRelationship.related_resource_id
            )
        ).all()
        assert connection.scalar(select(func.count()).select_from(Incident)) == 30
        assert connection.scalar(
            select(func.count()).select_from(Incident).where(Incident.is_synthetic.is_(True))
        ) == 30
        assert connection.scalar(select(func.count()).select_from(IncidentEvent)) == 31
        assert connection.scalar(select(func.count()).select_from(EvidenceItem)) == 33
        saved_evidence = connection.execute(
            select(EvidenceItem.__table__).order_by(EvidenceItem.id)
        ).all()
        assert (
            connection.scalar(select(func.count()).select_from(ActivityEvent)) == 1000
        )
        assert connection.scalar(select(func.count()).select_from(MetricSample)) >= 90
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
        connection.execute(
            User.__table__.insert().values(id=1, tenant_id=1, role="viewer")
        )
    result = run()
    assert result.returncode != 0
    assert "--reset" in result.stderr
    result = run("--if-empty")
    assert result.returncode == 0, result.stderr
    result = run("--if-empty", "--reset")
    assert result.returncode != 0
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(User)) == 1
        assert connection.scalar(select(func.count()).select_from(Resource)) == 200
        assert connection.scalar(select(func.count()).select_from(CostRecord)) == 18000
    result = run("--reset")
    assert result.returncode == 0, result.stderr
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(User)) == 0
        assert connection.scalar(select(func.count()).select_from(Resource)) == 200
        assert connection.execute(
            select(CostRecord.__table__).order_by(CostRecord.id)
        ).all() == saved_costs
        assert connection.execute(
            select(ResourceRelationship.__table__).order_by(
                ResourceRelationship.resource_id, ResourceRelationship.related_resource_id
            )
        ).all() == saved_links
        assert connection.execute(
            select(EvidenceItem.__table__).order_by(EvidenceItem.id)
        ).all() == saved_evidence
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()
