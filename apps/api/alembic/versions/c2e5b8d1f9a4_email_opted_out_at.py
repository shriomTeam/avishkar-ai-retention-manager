"""Remember when a patient unsubscribed from email, so a later sync or import cannot opt them in again

Revision ID: c2e5b8d1f9a4
Revises: b1f4a9c2d7e3
"""
import sqlalchemy as sa
from alembic import op

revision = "c2e5b8d1f9a4"
down_revision = "b1f4a9c2d7e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("patients", sa.Column("email_opted_out_at", sa.DateTime(timezone=True)), schema="retention")


def downgrade() -> None:
    op.drop_column("patients", "email_opted_out_at", schema="retention")
