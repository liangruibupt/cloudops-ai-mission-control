"""persistent investigations

Revision ID: 5c92ae470b1f
Revises: 8d34b9e97a21
"""

import sqlalchemy as sa
from alembic import op

revision = "5c92ae470b1f"
down_revision = "8d34b9e97a21"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "investigations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("question", sa.String(), nullable=False),
        sa.Column("incident_id", sa.Integer(), sa.ForeignKey("incidents.id")),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("progress", sa.Integer(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("error", sa.String()),
        sa.Column("provider", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("cancel_requested", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled', "
            "'timed_out', 'interrupted')",
            name="ck_investigations_status",
        ),
    )
    op.create_index("ix_investigations_tenant_id", "investigations", ["tenant_id"])
    op.create_table(
        "investigation_steps",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("investigation_id", sa.Integer(), sa.ForeignKey("investigations.id"), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(50), nullable=False),
        sa.Column("tool_name", sa.String(255), nullable=False),
        sa.Column("arguments", sa.JSON(), nullable=False),
        sa.Column("result_summary", sa.String(), nullable=False),
        sa.Column("cited_evidence_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("investigation_id", "sequence"),
    )
    op.create_index("ix_investigation_steps_tenant_id", "investigation_steps", ["tenant_id"])
    op.create_index("ix_investigation_steps_investigation_id", "investigation_steps", ["investigation_id"])


def downgrade():
    op.drop_index("ix_investigation_steps_investigation_id", table_name="investigation_steps")
    op.drop_index("ix_investigation_steps_tenant_id", table_name="investigation_steps")
    op.drop_table("investigation_steps")
    op.drop_index("ix_investigations_tenant_id", table_name="investigations")
    op.drop_table("investigations")
