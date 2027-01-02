"""WhatsApp coexistence: when the clinic was onboarded, and the state of its two syncs

Revision ID: b7d2f9a4c6e1
Revises: b4d7e1a9c3f6
"""

import sqlalchemy as sa
from alembic import op

revision = "b7d2f9a4c6e1"
down_revision = "b4d7e1a9c3f6"
branch_labels = None
depends_on = None

COLUMNS = (
    ("onboarded_at", sa.DateTime(timezone=True)),
    ("contacts_sync_state", sa.String(12)),
    ("contacts_sync_at", sa.DateTime(timezone=True)),
    ("history_sync_state", sa.String(12)),
    ("history_sync_at", sa.DateTime(timezone=True)),
)


def upgrade() -> None:
    for name, kind in COLUMNS:
        op.add_column("whatsapp_accounts", sa.Column(name, kind, nullable=True), schema="retention")


def downgrade() -> None:
    for name, _ in reversed(COLUMNS):
        op.drop_column("whatsapp_accounts", name, schema="retention")
