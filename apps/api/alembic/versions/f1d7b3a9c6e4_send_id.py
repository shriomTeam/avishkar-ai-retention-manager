"""Messages approved together from one card share a send_id, so the weekly limit counts them as one contact

Revision ID: f1d7b3a9c6e4
Revises: e8c4a1f7b2d5
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "f1d7b3a9c6e4"
down_revision = "e8c4a1f7b2d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("actions", sa.Column("send_id", UUID(as_uuid=True)), schema="retention")


def downgrade() -> None:
    op.drop_column("actions", "send_id", schema="retention")
