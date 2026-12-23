import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import create_engine, func, select, text

from app.persistence.models import (
    ActivityEvent,
    Incident,
    MetricSample,
    Resource,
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
    assert any(
        "04:30" in incident["summary"] and incident["id"] in incident_ids
        for incident in data["incidents"]
    )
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
        assert connection.scalar(select(func.count()).select_from(Incident)) == 30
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
    result = run("--reset")
    assert result.returncode == 0, result.stderr
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(User)) == 0
        assert connection.scalar(select(func.count()).select_from(Resource)) == 200
        assert connection.execute(text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()
