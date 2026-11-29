"""sync status columns

Revision ID: e27d0f925d6d
Revises: 5c41ee69b11d
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "e27d0f925d6d"
down_revision = "5c41ee69b11d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("connections", sa.Column("sync_started_at", sa.DateTime(timezone=True), nullable=True), schema="retention")
    # server_default fills existing rows. The model also sets a default for new rows.
    op.add_column(
        "connections",
        sa.Column("last_stats", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        schema="retention",
    )


def downgrade() -> None:
    op.drop_column("connections", "last_stats", schema="retention")
    op.drop_column("connections", "sync_started_at", schema="retention")
