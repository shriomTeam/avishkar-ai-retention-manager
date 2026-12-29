"""Connect WhatsApp: each clinic's own number through Meta's Embedded Signup

Revision ID: a3e5c7d9b1f2
Revises: d6b2c8f4e1a7
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a3e5c7d9b1f2"
down_revision = "d6b2c8f4e1a7"
branch_labels = None
depends_on = None

S = "retention"
LIVE = "status != 'disconnected'"


def upgrade() -> None:
    op.create_table(
        "whatsapp_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column("waba_id", sa.String(40), nullable=False),
        sa.Column("phone_number_id", sa.String(40), nullable=False),
        sa.Column("business_id", sa.String(40)),
        sa.Column("display_number", sa.String(40)),
        sa.Column("verified_name", sa.String(200)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("coexistence", sa.Boolean, nullable=False),
        sa.Column("token_enc", sa.Text),
        sa.Column("pin_enc", sa.Text),
        sa.Column("token_verified_at", sa.DateTime(timezone=True)),
        sa.Column("webhook_subscribed_at", sa.DateTime(timezone=True)),
        sa.Column("registered_at", sa.DateTime(timezone=True)),
        sa.Column("failed_step", sa.String(20)),
        sa.Column("last_error", sa.String(40)),
        sa.Column("connected_by", sa.String(200)),
        sa.Column("connected_at", sa.DateTime(timezone=True)),
        sa.Column("disconnected_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        schema=S,
    )
    op.create_index("ix_whatsapp_accounts_tenant_id", "whatsapp_accounts", ["tenant_id"], schema=S)
    for name, col in (("uq_wa_live_tenant", "tenant_id"), ("uq_wa_live_phone", "phone_number_id"),
                      ("uq_wa_live_waba", "waba_id")):
        op.create_index(name, "whatsapp_accounts", [col], unique=True, schema=S, postgresql_where=sa.text(LIVE))
    op.create_table(
        "whatsapp_webhook_seen",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        schema=S,
    )


def downgrade() -> None:
    op.drop_table("whatsapp_webhook_seen", schema=S)
    op.drop_table("whatsapp_accounts", schema=S)
