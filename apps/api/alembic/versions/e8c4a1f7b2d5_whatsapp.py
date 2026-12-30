"""WhatsApp: the clinic's sender, patient consent, and Meta's approval of each message

Revision ID: e8c4a1f7b2d5
Revises: d6b2c8f4e1a7
"""
import sqlalchemy as sa
from alembic import op

revision = "e8c4a1f7b2d5"
down_revision = "d6b2c8f4e1a7"
branch_labels = None
depends_on = None

S = "retention"
TEMPLATE = (("wa_body", sa.Text), ("wa_sid", sa.String(40)), ("wa_status", sa.String(12)), ("wa_reason", sa.String(300)),
            ("wa_checked_at", sa.DateTime(timezone=True)))


def upgrade() -> None:
    op.add_column("tenants", sa.Column("whatsapp_from_number", sa.String(32)), schema=S)
    op.create_unique_constraint("tenants_whatsapp_from_number_key", "tenants", ["whatsapp_from_number"], schema=S)
    op.add_column("patients", sa.Column("whatsapp_opt_in", sa.Boolean, nullable=False, server_default=sa.false()), schema=S)
    op.add_column("patients", sa.Column("whatsapp_opted_out_at", sa.DateTime(timezone=True)), schema=S)
    for name, kind in TEMPLATE:
        op.add_column("message_templates", sa.Column(name, kind), schema=S)


def downgrade() -> None:
    for name, _ in reversed(TEMPLATE):
        op.drop_column("message_templates", name, schema=S)
    op.drop_column("patients", "whatsapp_opted_out_at", schema=S)
    op.drop_column("patients", "whatsapp_opt_in", schema=S)
    op.drop_constraint("tenants_whatsapp_from_number_key", "tenants", schema=S)
    op.drop_column("tenants", "whatsapp_from_number", schema=S)
