"""One card can go out by text, email and a call task: channel list, open-action index per channel

Revision ID: d9a3b6c1e5f4
Revises: c4d8e1f2a7b9
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "d9a3b6c1e5f4"
down_revision = "c4d8e1f2a7b9"
branch_labels = None
depends_on = None

OPEN = "status in ('pending_ai','awaiting_approval','approved','sent')"


def upgrade() -> None:
    op.add_column("actions", sa.Column("channels", pg.JSONB(), nullable=False, server_default="[]"), schema="retention")
    op.drop_index("uq_actions_open", table_name="actions", schema="retention")
    op.create_index("uq_actions_open", "actions", ["tenant_id", "patient_id", "kind", "channel"], unique=True,
                    schema="retention", postgresql_where=sa.text(OPEN))


def downgrade() -> None:
    op.drop_index("uq_actions_open", table_name="actions", schema="retention")
    op.create_index("uq_actions_open", "actions", ["tenant_id", "patient_id", "kind"], unique=True,
                    schema="retention", postgresql_where=sa.text(OPEN))
    op.drop_column("actions", "channels", schema="retention")
