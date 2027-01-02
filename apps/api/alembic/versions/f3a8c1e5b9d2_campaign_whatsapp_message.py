"""Which approved WhatsApp message a campaign used

Revision ID: f3a8c1e5b9d2
Revises: b4d7e1a9c3f6
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f3a8c1e5b9d2"
down_revision = "b4d7e1a9c3f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("campaigns", sa.Column("whatsapp_template_id", postgresql.UUID(as_uuid=True)), schema="retention")


def downgrade() -> None:
    op.drop_column("campaigns", "whatsapp_template_id", schema="retention")
