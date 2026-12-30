"""WhatsApp consent of its own (yes, no, never asked) and the category Meta gave each message

`whatsapp_opt_in` was false for everyone who had not agreed. It is now empty until the patient is asked, so that a "no"
in a clinic's file counts even where consent to texts covers WhatsApp.

Revision ID: c7b1e5d9f3a2
Revises: b4d8f2a6c1e3
"""
import sqlalchemy as sa
from alembic import op

revision = "c7b1e5d9f3a2"
down_revision = "b4d8f2a6c1e3"
branch_labels = None
depends_on = None

S = "retention"


def upgrade() -> None:
    op.alter_column("patients", "whatsapp_opt_in", nullable=True, server_default=None, schema=S)
    # Nobody could record a "no" before, only a STOP, and that has its own date.
    op.execute(f"update {S}.patients set whatsapp_opt_in = null "
               "where not whatsapp_opt_in and whatsapp_opted_out_at is null and anonymised_at is null")
    op.add_column("message_templates", sa.Column("wa_category", sa.String(16)), schema=S)
    op.execute(f"update {S}.message_templates set wa_category = 'marketing' where wa_sid is not null")


def downgrade() -> None:
    op.drop_column("message_templates", "wa_category", schema=S)
    op.execute(f"update {S}.patients set whatsapp_opt_in = false where whatsapp_opt_in is null")
    op.alter_column("patients", "whatsapp_opt_in", nullable=False, server_default=sa.false(), schema=S)
