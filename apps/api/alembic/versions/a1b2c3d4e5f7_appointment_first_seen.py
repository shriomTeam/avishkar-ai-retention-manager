"""The new attribution rule: when an appointment first reached us, and a hold on earlier results.

first_seen_at serves bookings whose file has no booking date. Existing rows stay empty: we do not know when they
first appeared.

Clinics that exist at upgrade time get `attribution_hold_before`: automatic runs leave the results of sends made
before it exactly as stored, until the attribution job is run with ATTRIBUTION_APPLY=1.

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
    op.execute("UPDATE retention.tenants "
               "SET settings = settings || jsonb_build_object('attribution_hold_before', now())")


def downgrade() -> None:
    op.execute("UPDATE retention.tenants SET settings = settings - 'attribution_hold_before'")
    op.drop_column("appointments", "first_seen_at", schema="retention")
