"""nurture: service intervals, client journeys, imports; actions.meta

Revision ID: b5d2e8f1c9a4
Revises: e4a7d1c3b8f2
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b5d2e8f1c9a4"
down_revision = "e4a7d1c3b8f2"
branch_labels = None
depends_on = None

S = "retention"


def _tenant():
    return sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("retention.tenants.id"), nullable=False,
                     index=True)


def upgrade() -> None:
    op.add_column("actions", sa.Column("meta", postgresql.JSONB(), nullable=False, server_default="{}"), schema=S)
    op.create_table(
        "nurture_services",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("category", sa.String(300)),
        sa.Column("family", sa.String(200), nullable=False),
        sa.Column("interval_days", sa.Integer()),
        sa.Column("is_addon", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("source", sa.String(16), nullable=False, server_default="rule"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("visits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "key"),
        schema=S,
    )
    op.create_table(
        "nurture_journeys",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("retention.patients.id"), nullable=False,
                  index=True),
        sa.Column("family", sa.String(200), nullable=False),
        sa.Column("service_name", sa.String(300), nullable=False),
        sa.Column("last_visit_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("interval_days", sa.Integer(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=False, index=True),
        sa.Column("next_appt_at", sa.DateTime(timezone=True)),
        sa.Column("stage", sa.String(16), nullable=False, index=True),
        sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("steps", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("rebooked_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "patient_id", "family"),
        schema=S,
    )
    op.create_table(
        "nurture_imports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        _tenant(),
        sa.Column("filename", sa.String(200), nullable=False),
        sa.Column("sheet", sa.String(200), nullable=False),
        sa.Column("signature", sa.String(64), nullable=False, index=True),
        sa.Column("mapping", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("options", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("stats", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_by", sa.String(320), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=S,
    )


def downgrade() -> None:
    op.drop_table("nurture_imports", schema=S)
    op.drop_table("nurture_journeys", schema=S)
    op.drop_table("nurture_services", schema=S)
    op.drop_column("actions", "meta", schema=S)
