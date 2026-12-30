"""Merge WhatsApp sending with Connect WhatsApp: a clinic sends from the number it connected

Both branches start at d6b2c8f4e1a7. Joining them here, rather than moving one behind the other, upgrades a database
that already has either one.

Revision ID: b4d8f2a6c1e3
Revises: f3c9a6b2d4e1, a9d4e6b1c7f3
"""
import sqlalchemy as sa
from alembic import op

revision = "b4d8f2a6c1e3"
down_revision = ("f3c9a6b2d4e1", "a9d4e6b1c7f3")
branch_labels = None
depends_on = None

S = "retention"
NUMBER = "'+' || regexp_replace(a.display_number, '[^0-9]', '', 'g')"


def upgrade() -> None:
    op.add_column("whatsapp_accounts", sa.Column("quality", sa.String(16)), schema=S)
    op.add_column("whatsapp_accounts", sa.Column("token_expires_at", sa.DateTime(timezone=True)), schema=S)
    # Clinics that connected before sending existed. Nothing goes out by itself: the owner still confirms consent, Meta
    # approves each message, and staff approve each card.
    op.execute(f"""
        insert into {S}.whatsapp_providers (tenant_id, provider, by_admin, updated_by, updated_at)
        select tenant_id, 'meta', false, coalesce(connected_by, ''), now() from {S}.whatsapp_accounts a
        where status <> 'disconnected' and connected_at is not null
          and not exists (select 1 from {S}.whatsapp_providers p where p.tenant_id = a.tenant_id)""")
    op.execute(f"""
        update {S}.tenants t set whatsapp_from_number = {NUMBER} from {S}.whatsapp_accounts a
        where a.tenant_id = t.id and a.status <> 'disconnected' and a.connected_at is not null
          and t.whatsapp_from_number is null and {NUMBER} ~ '^[+][1-9][0-9]{{7,14}}$'
          and not exists (select 1 from {S}.tenants o where o.whatsapp_from_number = {NUMBER})
          and (select count(*) from {S}.whatsapp_accounts b where b.status <> 'disconnected'
               and b.display_number = a.display_number) = 1""")


def downgrade() -> None:
    op.drop_column("whatsapp_accounts", "token_expires_at", schema=S)
    op.drop_column("whatsapp_accounts", "quality", schema=S)
