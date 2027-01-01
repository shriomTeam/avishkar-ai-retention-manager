"""Avishkar platform access: a staff list, a per-clinic switch, and support sessions

`platform_staff` are the Avishkar people who may sign in to /admin and open a clinic. They are never rows in
`users`, so they can never appear in a clinic's Team screen. `tenants.platform_access_enabled` is the per-clinic
switch. `sessions.tenant_id` carries the clinic a support session was opened for.

Revision ID: e2f7a9c4b6d1
Revises: c7b1e5d9f3a2
"""
import sqlalchemy as sa
from alembic import op

revision = "e2f7a9c4b6d1"
down_revision = "c7b1e5d9f3a2"
branch_labels = None
depends_on = None

S = "retention"


def upgrade() -> None:
    op.create_table(
        "platform_staff",
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("name", sa.String(200), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False, server_default=""),
        sa.UniqueConstraint("email", name="uq_platform_staff_email"),
        schema=S,
    )
    # The switch starts on: the gate that matters is the staff list, which starts empty.
    op.add_column("tenants", sa.Column("platform_access_enabled", sa.Boolean(), nullable=False,
                                       server_default=sa.true()), schema=S)
    op.add_column("sessions", sa.Column("tenant_id", sa.dialects.postgresql.UUID(as_uuid=True)), schema=S)
    op.create_foreign_key("fk_sessions_tenant", "sessions", "tenants", ["tenant_id"], ["id"],
                          source_schema=S, referent_schema=S, ondelete="CASCADE")


def downgrade() -> None:
    op.drop_constraint("fk_sessions_tenant", "sessions", schema=S, type_="foreignkey")
    op.drop_column("sessions", "tenant_id", schema=S)
    op.drop_column("tenants", "platform_access_enabled", schema=S)
    op.drop_table("platform_staff", schema=S)
