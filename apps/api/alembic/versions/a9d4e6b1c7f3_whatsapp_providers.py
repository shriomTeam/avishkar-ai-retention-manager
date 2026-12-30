"""WhatsApp providers: our app at Meta, each clinic's provider and keys, and which account approved a wording

Revision ID: a9d4e6b1c7f3
Revises: f1d7b3a9c6e4
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "a9d4e6b1c7f3"
down_revision = "f1d7b3a9c6e4"
branch_labels = None
depends_on = None

S = "retention"


def upgrade() -> None:
    op.create_table(
        "whatsapp_apps",
        sa.Column("provider", sa.String(16), primary_key=True),
        sa.Column("app_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("secrets_enc", sa.Text, nullable=False),
        sa.Column("updated_by", sa.String(320), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        schema=S)
    op.create_table(
        "whatsapp_accounts",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey(f"{S}.tenants.id"), nullable=False, unique=True),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("number", sa.String(32)),
        sa.Column("account_ref", sa.String(64)),
        sa.Column("sender_ref", sa.String(64)),
        sa.Column("token_enc", sa.Text),
        sa.Column("info", pg.JSONB, nullable=False),
        sa.Column("problem", sa.String(300)),
        sa.Column("updated_by", sa.String(320), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        schema=S)
    op.create_index("uq_whatsapp_accounts_sender", "whatsapp_accounts", ["sender_ref"], unique=True, schema=S)
    op.create_index("ix_retention_whatsapp_accounts_account_ref", "whatsapp_accounts", ["account_ref"], schema=S)
    op.alter_column("message_templates", "wa_sid", type_=sa.String(120), schema=S)
    op.add_column("message_templates", sa.Column("wa_account", sa.String(80)), schema=S)
    op.execute(f"update {S}.message_templates set wa_account = case when wa_sid like 'mock-%' then 'mock' else 'twilio' end where wa_sid is not null")


def downgrade() -> None:
    op.drop_column("message_templates", "wa_account", schema=S)
    op.execute(f"update {S}.message_templates set wa_sid = null, wa_status = null where length(wa_sid) > 40")
    op.alter_column("message_templates", "wa_sid", type_=sa.String(40), schema=S)
    op.drop_table("whatsapp_accounts", schema=S)
    op.drop_table("whatsapp_apps", schema=S)
