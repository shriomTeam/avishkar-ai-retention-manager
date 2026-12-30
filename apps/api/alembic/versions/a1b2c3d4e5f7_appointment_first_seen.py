"""When an appointment first reached us.

first_seen_at serves bookings whose file has no booking date. Existing rows stay empty: we do not know when they
first appeared.

Revision ID: a1b2c3d4e5f7
Revises: c3f7a1e9b4d6
"""

import sqlalchemy as sa

from alembic import op

revision = "a1b2c3d4e5f7"
down_revision = "c3f7a1e9b4d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("appointments", sa.Column("first_seen_at", sa.DateTime(timezone=True)), schema="retention")


def downgrade() -> None:
    op.drop_column("appointments", "first_seen_at", schema="retention")
