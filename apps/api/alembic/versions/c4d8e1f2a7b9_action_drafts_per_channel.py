"""Keep the AI draft for every channel (Text / Email / Call) on each action

Revision ID: c4d8e1f2a7b9
Revises: b7e2f4a91c3d
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "c4d8e1f2a7b9"
down_revision = "b7e2f4a91c3d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("actions", sa.Column("drafts", pg.JSONB(), nullable=False, server_default="{}"), schema="retention")


def downgrade() -> None:
    op.drop_column("actions", "drafts", schema="retention")
