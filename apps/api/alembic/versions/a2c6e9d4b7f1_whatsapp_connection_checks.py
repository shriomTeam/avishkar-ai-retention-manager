"""When each WhatsApp connection was last checked with Meta

Revision ID: a2c6e9d4b7f1
Revises: c7b1e5d9f3a2
"""
import sqlalchemy as sa
from alembic import op

revision = "a2c6e9d4b7f1"
down_revision = "c7b1e5d9f3a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("whatsapp_accounts", sa.Column("checked_at", sa.DateTime(timezone=True)), schema="retention")


def downgrade() -> None:
    op.drop_column("whatsapp_accounts", "checked_at", schema="retention")
