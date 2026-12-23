"""Approvals, automation executions, and audit log.

Revision ID: 1f52ac479a63
Revises: 5c92ae470b1f
"""

import sqlalchemy as sa
from alembic import op

revision = "1f52ac479a63"
down_revision = "5c92ae470b1f"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("users", "resources", "investigations", "investigation_notes"):
        op.create_index(f"ux_{table}_tenant_id_id", table, ["tenant_id", "id"], unique=True)
    op.create_table(
        "approval_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("requester_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("source", sa.Enum("user", "agent", name="approvalsource",
                                   native_enum=False, create_constraint=True), nullable=False),
        sa.Column("investigation_id", sa.Integer(), sa.ForeignKey("investigations.id")),
        sa.Column("investigation_note_id", sa.Integer(), sa.ForeignKey("investigation_notes.id"),
                  unique=True),
        sa.Column(
            "operation",
            sa.Enum("start_vm", "stop_vm", "restart_vm", "create_incident", "add_tag",
                    "generate_report", name="approvaloperation", native_enum=False,
                    create_constraint=True),
            nullable=False,
        ),
        sa.Column("target_resource_id", sa.Integer(), sa.ForeignKey("resources.id")),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("change_preview", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("pending", "approved", "rejected", "expired", "executing", "succeeded",
                    "failed", "compensated", name="approvalstatus", native_enum=False,
                    create_constraint=True),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_comment", sa.String()),
        sa.Column("idempotency_key", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key"),
        sa.ForeignKeyConstraint(["tenant_id", "requester_user_id"], ["users.tenant_id", "users.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "decided_by_user_id"], ["users.tenant_id", "users.id"]),
        sa.ForeignKeyConstraint(
            ["tenant_id", "investigation_id"], ["investigations.tenant_id", "investigations.id"]
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "investigation_note_id"],
            ["investigation_notes.tenant_id", "investigation_notes.id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "target_resource_id"], ["resources.tenant_id", "resources.id"]
        ),
    )
    op.create_index("ix_approval_requests_tenant_id", "approval_requests", ["tenant_id"])
    op.create_index(
        "ux_approval_requests_tenant_id_id", "approval_requests", ["tenant_id", "id"], unique=True
    )
    op.create_table(
        "automation_executions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("approval_request_id", sa.Integer(), sa.ForeignKey("approval_requests.id"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("error", sa.String()),
        sa.Column("result", sa.JSON()),
        sa.Column("compensation_status", sa.String(50)),
        sa.Column("compensation_result", sa.JSON()),
        sa.Column("idempotency_key", sa.String(255), nullable=False),
        sa.UniqueConstraint("tenant_id", "approval_request_id", "idempotency_key"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "approval_request_id"],
            ["approval_requests.tenant_id", "approval_requests.id"],
        ),
    )
    op.create_index("ix_automation_executions_tenant_id", "automation_executions", ["tenant_id"])
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("event_type", sa.String(255), nullable=False),
        sa.Column("action", sa.String(255), nullable=False),
        sa.Column("resource_type", sa.String(255), nullable=False),
        sa.Column("resource_id", sa.String(255), nullable=False),
        sa.Column("outcome", sa.String(255), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("ip", sa.String(45)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "actor_user_id"], ["users.tenant_id", "users.id"]),
    )
    op.create_index("ix_audit_log_tenant_id", "audit_log", ["tenant_id"])
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        for operation in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER audit_log_no_{operation.lower()} BEFORE {operation} ON audit_log "
                "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END"
            )
    elif dialect == "postgresql":
        op.execute(
            "CREATE FUNCTION audit_log_append_only() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql"
        )
        op.execute(
            "CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log "
            "FOR EACH ROW EXECUTE FUNCTION audit_log_append_only()"
        )


def downgrade():
    op.drop_table("audit_log")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION audit_log_append_only()")
    op.drop_table("automation_executions")
    op.drop_table("approval_requests")
    for table in ("users", "resources", "investigations", "investigation_notes"):
        op.drop_index(f"ux_{table}_tenant_id_id", table_name=table)
