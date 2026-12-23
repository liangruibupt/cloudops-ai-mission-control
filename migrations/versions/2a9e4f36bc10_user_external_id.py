"""Add tenant-scoped external user identity.

Revision ID: 2a9e4f36bc10
Revises: 1f52ac479a63
"""

import sqlalchemy as sa
from alembic import op

revision = "2a9e4f36bc10"
down_revision = "1f52ac479a63"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("external_id", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("auth_disabled", sa.Boolean(), nullable=True))
    op.create_index("uq_users_tenant_external_id", "users", ["tenant_id", "external_id"], unique=True)


def downgrade():
    op.drop_index("uq_users_tenant_external_id", table_name="users")
    op.drop_column("users", "auth_disabled")
    op.drop_column("users", "external_id")
