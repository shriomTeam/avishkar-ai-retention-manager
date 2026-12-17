"""campaigns can send texts as well as emails

Revision ID: e4a7d1c3b8f2
Revises: d3f6c9a2e1b5
"""

import sqlalchemy as sa
from alembic import op

revision = "e4a7d1c3b8f2"
down_revision = "d3f6c9a2e1b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("campaigns", sa.Column("sms_body", sa.Text(), nullable=True), schema="retention")
    op.add_column("campaigns", sa.Column("channels", sa.String(40), nullable=False, server_default="email"), schema="retention")


def downgrade() -> None:
    op.drop_column("campaigns", "channels", schema="retention")
    op.drop_column("campaigns", "sms_body", schema="retention")
