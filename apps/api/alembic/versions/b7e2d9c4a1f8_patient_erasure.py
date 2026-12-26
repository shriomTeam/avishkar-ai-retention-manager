"""A patient's data can be deleted: mark the emptied record

Revision ID: b7e2d9c4a1f8
Revises: f3c9a6b2d4e1
"""

import sqlalchemy as sa

from alembic import op

revision = "b7e2d9c4a1f8"
down_revision = "f3c9a6b2d4e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("patients", sa.Column("erased_at", sa.DateTime(timezone=True), nullable=True), schema="retention")


def downgrade() -> None:
    op.drop_column("patients", "erased_at", schema="retention")
