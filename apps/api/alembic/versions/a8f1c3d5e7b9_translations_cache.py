"""translations: stored display translations of messages

Revision ID: a8f1c3d5e7b9
Revises: f3b8c2d6a1e7
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a8f1c3d5e7b9"
down_revision = "f3b8c2d6a1e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "translations",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("retention.tenants.id"), primary_key=True),
        sa.Column("lang", sa.String(5), primary_key=True),
        sa.Column("source_hash", sa.String(64), primary_key=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema="retention",
    )


def downgrade() -> None:
    op.drop_table("translations", schema="retention")
