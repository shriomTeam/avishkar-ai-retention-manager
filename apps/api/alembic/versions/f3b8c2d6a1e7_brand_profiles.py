"""brand profiles: each clinic's voice and knowledge base

Revision ID: f3b8c2d6a1e7
Revises: d9a3b6c1e5f4
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f3b8c2d6a1e7"
down_revision = "d9a3b6c1e5f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "brand_profiles",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("retention.tenants.id"), primary_key=True),
        sa.Column("profile", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by", sa.String(320), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema="retention",
    )


def downgrade() -> None:
    op.drop_table("brand_profiles", schema="retention")
