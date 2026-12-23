"""incident investigation details

Revision ID: 8d34b9e97a21
Revises: 26d8d224a2c4
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8d34b9e97a21"
down_revision: str | Sequence[str] | None = "26d8d224a2c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("incidents", sa.Column("root_cause_hypothesis", sa.String(), nullable=True))
    op.add_column("incidents", sa.Column("hypothesis_confidence", sa.String(255), nullable=True))
    op.add_column("incidents", sa.Column("recommended_remediation", sa.String(), nullable=True))
    op.add_column(
        "incidents",
        sa.Column("is_synthetic", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_table(
        "incident_events",
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("incident_id", sa.Integer(), sa.ForeignKey("incidents.id"), primary_key=True),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("activity_events.id"), primary_key=True),
    )
    op.create_index("ix_incident_events_tenant_id", "incident_events", ["tenant_id"])
    op.create_table(
        "investigation_notes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("incident_id", sa.Integer(), sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("author", sa.String(255), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text", sa.String(), nullable=False),
    )
    op.create_index("ix_investigation_notes_tenant_id", "investigation_notes", ["tenant_id"])
    op.create_table(
        "evidence_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("incident_id", sa.Integer(), sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("activity_event_id", sa.Integer(), sa.ForeignKey("activity_events.id")),
        sa.Column("metric_sample_id", sa.Integer(), sa.ForeignKey("metric_samples.id")),
        sa.Column("description", sa.String(), nullable=False),
        sa.CheckConstraint(
            "(kind = 'observation' AND activity_event_id IS NOT NULL "
            "AND metric_sample_id IS NULL) OR "
            "(kind = 'metric' AND metric_sample_id IS NOT NULL "
            "AND activity_event_id IS NULL)",
            name="ck_evidence_items_kind_reference",
        ),
    )
    op.create_index("ix_evidence_items_tenant_id", "evidence_items", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_evidence_items_tenant_id", table_name="evidence_items")
    op.drop_table("evidence_items")
    op.drop_index("ix_investigation_notes_tenant_id", table_name="investigation_notes")
    op.drop_table("investigation_notes")
    op.drop_index("ix_incident_events_tenant_id", table_name="incident_events")
    op.drop_table("incident_events")
    op.drop_column("incidents", "is_synthetic")
    op.drop_column("incidents", "recommended_remediation")
    op.drop_column("incidents", "hypothesis_confidence")
    op.drop_column("incidents", "root_cause_hypothesis")
