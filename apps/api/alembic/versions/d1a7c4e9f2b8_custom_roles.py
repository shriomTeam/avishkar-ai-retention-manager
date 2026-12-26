"""Custom roles: a clinic's own roles, and the role a user has

Revision ID: d1a7c4e9f2b8
Revises: c3f7a1e9b4d6
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "d1a7c4e9f2b8"
down_revision = "c3f7a1e9b4d6"
branch_labels = None
depends_on = None

SCHEMA = "retention"


def upgrade() -> None:
    op.create_table(
        "roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{SCHEMA}.tenants.id"), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("permissions", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "name"),
        schema=SCHEMA,
    )
    op.create_index("ix_retention_roles_tenant_id", "roles", ["tenant_id"], schema=SCHEMA)
    op.add_column("users", sa.Column("custom_role_id", postgresql.UUID(as_uuid=True), nullable=True), schema=SCHEMA)
    op.create_foreign_key("users_custom_role_id_fkey", "users", "roles", ["custom_role_id"], ["id"],
                          source_schema=SCHEMA, referent_schema=SCHEMA)


def downgrade() -> None:
    op.drop_constraint("users_custom_role_id_fkey", "users", schema=SCHEMA, type_="foreignkey")
    op.drop_column("users", "custom_role_id", schema=SCHEMA)
    op.drop_table("roles", schema=SCHEMA)
