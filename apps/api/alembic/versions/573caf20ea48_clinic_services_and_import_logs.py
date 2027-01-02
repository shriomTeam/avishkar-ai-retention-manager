"""One list of services for the clinic (clinic_services, was nurture_services), and a log of every uploaded file

Revision ID: 573caf20ea48
Revises: c7b1e5d9f3a2
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "573caf20ea48"
down_revision = "c7b1e5d9f3a2"
branch_labels = None
depends_on = None

S = "retention"


def upgrade() -> None:
    op.rename_table("nurture_services", "clinic_services", schema=S)
    op.execute("alter index if exists retention.ix_retention_nurture_services_tenant_id rename to ix_retention_clinic_services_tenant_id")
    op.add_column("clinic_services", sa.Column("duration_minutes", sa.Integer()), schema=S)
    op.add_column("clinic_services", sa.Column("price", sa.Numeric(12, 2)), schema=S)
    op.add_column("clinic_services", sa.Column("notes", sa.Text(), nullable=False, server_default=""), schema=S)

    op.create_table(
        "import_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("retention.tenants.id"), nullable=False, index=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("page", sa.String(32), nullable=False, server_default=""),
        sa.Column("filename", sa.String(200), nullable=False, server_default=""),
        sa.Column("file_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sheet", sa.String(200), nullable=False, server_default=""),
        sa.Column("header_row", sa.Integer()),
        sa.Column("headers", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("mapping", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("mapping_source", sa.String(16), nullable=False, server_default=""),
        sa.Column("ai_asked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ai_columns", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("consent_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("no_consent_column", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(16), nullable=False, server_default="done"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column("rows_read", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stats", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("skipped", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(320), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=S,
    )


def downgrade() -> None:
    op.drop_table("import_logs", schema=S)
    op.drop_column("clinic_services", "notes", schema=S)
    op.drop_column("clinic_services", "price", schema=S)
    op.drop_column("clinic_services", "duration_minutes", schema=S)
    op.execute("alter index if exists retention.ix_retention_clinic_services_tenant_id rename to ix_retention_nurture_services_tenant_id")
    op.rename_table("clinic_services", "nurture_services", schema=S)
