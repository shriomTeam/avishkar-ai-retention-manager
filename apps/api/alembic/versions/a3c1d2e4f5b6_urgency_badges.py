"""Badges show urgency (Critical, High, Watch); channel column holds in_person

Revision ID: a3c1d2e4f5b6
Revises: e27d0f925d6d
"""
import sqlalchemy as sa
from alembic import op

revision = "a3c1d2e4f5b6"
down_revision = "e27d0f925d6d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # "in_person" (talking point at the next visit) is longer than the old 8-character limit.
    op.alter_column("actions", "channel", type_=sa.String(16), existing_type=sa.String(8), schema="retention")
    # Old rows used the labels Package and Dormant. Recompute them from the priority number.
    op.execute("""
        UPDATE retention.actions SET
          badge_type  = CASE WHEN priority >= 80 THEN 'critical' WHEN priority >= 60 THEN 'high' ELSE 'watch' END,
          badge_label = CASE WHEN priority >= 80 THEN 'Critical' WHEN priority >= 60 THEN 'High' ELSE 'Watch' END
        WHERE badge_label IN ('Package', 'Dormant', 'Manual', 'Reply')
    """)


def downgrade() -> None:
    pass  # the old labels are not needed again
