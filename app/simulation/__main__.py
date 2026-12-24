import argparse
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import delete, insert, select, text

from app.core.config import get_settings
from app.persistence.base import Base
from app.persistence.models import (
    ActivityEvent,
    CloudAccount,
    CostRecord,
    EvidenceItem,
    Incident,
    IncidentEvent,
    IncidentResource,
    InvestigationNote,
    MetricSample,
    Resource,
    ResourceRelationship,
    Role,
    Tenant,
    User,
)
from app.persistence.session import engine
from app.simulation import generate

MODELS = (
    Tenant,
    CloudAccount,
    Resource,
    ResourceRelationship,
    CostRecord,
    ActivityEvent,
    MetricSample,
    Incident,
    IncidentResource,
    IncidentEvent,
    InvestigationNote,
    EvidenceItem,
)
TIME_FIELDS = {"last_synced_at", "timestamp", "detected_at"}
DEMO_USERS = {
    "viewer": (1, Role.viewer),
    "operator": (1, Role.operator),
    "requester": (1, Role.operator),
    "approval-admin": (1, Role.admin),
    "tenant2": (2, Role.viewer),
}


def seed_demo_users(connection) -> None:
    settings = get_settings()
    if not (settings.demo_seed_users and settings.auth_mode == "dev"
            and (settings.app_env or "").lower() == "development"):
        return
    tenants = dict(connection.execute(select(Tenant.id, Tenant.name)).all())
    if any(tenants.get(i) != f"Synthetic tenant {i}" for i in (1, 2)):
        return
    for name, (tenant_id, role) in DEMO_USERS.items():
        external_id = f"demo:{name}"
        exists = connection.scalar(
            select(User.id).where(User.tenant_id == tenant_id, User.external_id == external_id)
        )
        if exists is None:
            connection.execute(insert(User).values(
                tenant_id=tenant_id, external_id=external_id, role=role
            ))


def seed_database(seed: int, reset: bool = False, if_empty: bool = False) -> bool:
    dataset = generate(seed)
    command.upgrade(
        Config(str(Path(__file__).resolve().parents[2] / "alembic.ini")), "head"
    )
    with engine.begin() as connection:
        tables = [model.__table__ for model in (*MODELS, User)]
        if reset:
            for table in reversed(Base.metadata.sorted_tables):
                connection.execute(delete(table))
        elif any(
            connection.execute(select(table).limit(1)).first() for table in tables
        ):
            if if_empty:
                seed_demo_users(connection)
                return False
            raise ValueError(
                "Database is not empty; use --reset to delete existing data."
            )

        for model in MODELS:
            table = model.__table__
            rows = [
                {
                    key: datetime.fromisoformat(value)
                    if key in TIME_FIELDS and value
                    else date.fromisoformat(value)
                    if key == "date"
                    else Decimal(value)
                    if key == "amount"
                    else value
                    for key, value in row.items()
                }
                for row in dataset[table.name]
            ]
            if not rows:
                continue
            connection.execute(insert(table), rows)
            if connection.dialect.name == "postgresql" and "id" in table.c:
                connection.execute(
                    text(
                        "SELECT setval(pg_get_serial_sequence(:table_name, 'id'), "
                        "(SELECT MAX(id) FROM " + table.name + "), true)"
                    ),
                    {"table_name": table.name},
                )
        seed_demo_users(connection)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic simulation data.")
    commands = parser.add_subparsers(dest="command", required=True)
    seed_parser = commands.add_parser("seed", help="Seed an empty database.")
    seed_parser.add_argument("--seed", type=int, required=True)
    mode = seed_parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--reset",
        action="store_true",
        help="Delete all existing application data first.",
    )
    mode.add_argument(
        "--if-empty",
        action="store_true",
        help="Leave existing application data unchanged.",
    )
    args = parser.parse_args()
    try:
        seeded = seed_database(args.seed, args.reset, args.if_empty)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    if seeded:
        print(f"Seeded synthetic data with seed {args.seed}.")
    else:
        print("Database is not empty; existing data was left unchanged.")


if __name__ == "__main__":
    main()
