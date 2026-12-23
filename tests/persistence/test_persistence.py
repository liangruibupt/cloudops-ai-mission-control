import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.persistence import session as session_module
from app.persistence.base import Base
from app.persistence.models import (
    ActivityEvent,
    CloudAccount,
    EvidenceItem,
    Incident,
    IncidentEvent,
    IncidentResource,
    InvestigationNote,
    MetricSample,
    Provider,
    Resource,
    Role,
    Tenant,
    User,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_models_and_relationships(engine):
    now = datetime.now(UTC)
    with Session(engine) as session:
        tenant = Tenant(name="example")
        user = User(tenant=tenant, role=Role.operator)
        account = CloudAccount(tenant=tenant, provider=Provider.azure)
        resource = Resource(
            tenant=tenant,
            cloud_account=account,
            provider=Provider.azure,
            resource_type="vm",
            region="region",
            state="running",
            tags={"environment": "test"},
            last_synced_at=now,
        )
        event = ActivityEvent(
            tenant=tenant,
            resource=resource,
            correlation_id="correlation",
            caller="caller",
            operation="start",
            timestamp=now,
            payload={"result": "success"},
        )
        metric = MetricSample(
            tenant=tenant, resource=resource, metric_name="cpu", timestamp=now, value=42.5
        )
        incident = Incident(
            tenant=tenant, severity="high", status="open", detected_at=now, summary="test",
            root_cause_hypothesis="Configuration change", hypothesis_confidence="medium",
            recommended_remediation="Review changes", is_synthetic=True,
        )
        link = IncidentResource(tenant=tenant, incident=incident, resource=resource)
        event_link = IncidentEvent(tenant=tenant, incident=incident, event=event)
        note = InvestigationNote(
            tenant=tenant, incident=incident, author="analyst", timestamp=now, text="Review"
        )
        observation = EvidenceItem(
            tenant=tenant, incident=incident, kind="observation",
            activity_event=event, description="Change observed",
        )
        evidence = EvidenceItem(
            tenant=tenant, incident=incident, kind="metric",
            metric_sample=metric, description="CPU observed",
        )
        session.add_all([user, event, metric, link, event_link, note, observation, evidence])
        session.commit()
        tenant_id, resource_id, incident_id = tenant.id, resource.id, incident.id
        session.expunge_all()

        tenant = session.get(Tenant, tenant_id)
        resource = session.get(Resource, resource_id)
        incident = session.get(Incident, incident_id)
        assert tenant.users[0].role == Role.operator
        assert tenant.cloud_accounts[0].resources == [resource]
        assert resource.tenant == tenant
        assert resource.tags == {"environment": "test"}
        assert resource.activity_events[0].payload == {"result": "success"}
        assert resource.metric_samples[0].value == 42.5
        assert incident.resource_links[0].resource == resource
        assert resource.incident_links[0].incident == incident
        assert incident.resource_links[0].tenant == tenant
        assert incident.is_synthetic and incident.hypothesis_confidence == "medium"
        assert incident.root_cause_hypothesis == "Configuration change"
        assert incident.recommended_remediation == "Review changes"
        assert incident.event_links[0].event == resource.activity_events[0]
        assert incident.notes[0].author == "analyst"
        assert incident.notes[0].text == "Review"
        assert {item.kind for item in incident.evidence} == {"observation", "metric"}
        assert next(item for item in incident.evidence if item.kind == "metric").metric_sample == (
            resource.metric_samples[0]
        )
        assert next(
            item for item in incident.evidence if item.kind == "observation"
        ).activity_event == resource.activity_events[0]

    inspector = inspect(engine)
    for table in set(Base.metadata.tables) - {"tenants"}:
        assert "tenant_id" in {column["name"] for column in inspector.get_columns(table)}
        assert any(
            index["column_names"] == ["tenant_id"] for index in inspector.get_indexes(table)
        )


@pytest.mark.parametrize("role", list(Role))
def test_roles(engine, role):
    with Session(engine) as session:
        session.add(User(tenant=Tenant(name="example"), role=role))
        session.commit()
        assert session.query(User).one().role == role


@pytest.mark.parametrize("provider", list(Provider))
def test_providers(engine, provider):
    with Session(engine) as session:
        session.add(CloudAccount(tenant=Tenant(name="example"), provider=provider))
        session.commit()
        assert session.query(CloudAccount).one().provider == provider


def test_invalid_enum_values_are_rejected_by_database(engine):
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO tenants (id, name) VALUES (1, 'example')"))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text("INSERT INTO users (tenant_id, role) VALUES (1, 'invalid')"))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text("INSERT INTO cloud_accounts (tenant_id, provider) VALUES (1, 'invalid')")
        )


@pytest.mark.parametrize(
    ("kind", "event_id", "metric_id"),
    [("observation", None, None), ("metric", 1, None), ("other", 1, None),
     ("observation", 1, 1)],
)
def test_evidence_requires_a_matching_reference(engine, kind, event_id, metric_id):
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            EvidenceItem.__table__.insert().values(
                tenant_id=1, incident_id=1, kind=kind, activity_event_id=event_id,
                metric_sample_id=metric_id, description="invalid",
            )
        )


def test_session_dependency_closes_and_rolls_back(engine, monkeypatch):
    monkeypatch.setattr(session_module, "SessionLocal", sessionmaker(bind=engine))
    dependency = session_module.get_session()
    session = next(dependency)
    session.add(Tenant(name="uncommitted"))
    session.flush()
    dependency.close()
    with Session(engine) as check:
        assert check.query(Tenant).count() == 0


def test_migration_upgrade_matches_models_and_downgrade(tmp_path):
    database = tmp_path / "test%db.sqlite"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{database}"}

    def alembic(*args):
        subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), *args],
            cwd=ROOT,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )

    alembic("upgrade", "head")
    engine = create_engine(env["DATABASE_URL"])
    with engine.connect() as connection:
        assert set(inspect(connection).get_table_names()) == set(Base.metadata.tables) | {
            "alembic_version"
        }
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []
    engine.dispose()

    alembic("downgrade", "67cb89ee586a")
    engine = create_engine(env["DATABASE_URL"])
    assert {"resources", "tenants"} <= set(inspect(engine).get_table_names())
    assert "cost_records" not in inspect(engine).get_table_names()
    assert "resource_relationships" not in inspect(engine).get_table_names()
    engine.dispose()
    alembic("upgrade", "head")
    alembic("downgrade", "base")
    engine = create_engine(env["DATABASE_URL"])
    assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    engine.dispose()


def test_migration_preserves_existing_incidents(tmp_path):
    database_url = f"sqlite:///{tmp_path / 'existing.db'}"
    env = {**os.environ, "DATABASE_URL": database_url}

    def upgrade(revision):
        subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"),
             "upgrade", revision],
            cwd=ROOT, env=env, check=True, capture_output=True, text=True,
        )

    upgrade("26d8d224a2c4")
    engine = create_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO tenants (id, name) VALUES (1, 'existing')"))
        connection.execute(text(
            "INSERT INTO incidents (id, tenant_id, severity, status, detected_at, summary) "
            "VALUES (1, 1, 'high', 'open', '2025-01-01 04:30:00', 'existing')"
        ))
    upgrade("head")
    with Session(engine) as session:
        incident = session.get(Incident, 1)
        assert incident.summary == "existing"
        assert incident.is_synthetic is False
        assert incident.root_cause_hypothesis is None
    engine.dispose()


def test_postgresql_url_has_a_driver():
    engine = create_engine("postgresql://")
    assert engine.dialect.name == "postgresql"
    engine.dispose()
