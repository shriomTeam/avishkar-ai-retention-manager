"""WhatsApp rates, and the rate and cost stored on each delivered message.

Revision ID: d4a6b8c0e2f3
Revises: c3f5a7b9d1e2
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "d4a6b8c0e2f3"
down_revision = "c3f5a7b9d1e2"
branch_labels = None
depends_on = None

_COLUMNS = (("wa_country", sa.String(2)), ("wa_category", sa.String(16)), ("wa_rate", sa.Numeric(12, 6)),
            ("wa_cost", sa.Numeric(12, 6)), ("wa_currency", sa.String(3)), ("wa_delivered_at", sa.DateTime(timezone=True)))


def upgrade() -> None:
    op.create_table(
        "whatsapp_rates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("retention.tenants.id"), nullable=False),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("category", sa.String(16), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("price", sa.Numeric(12, 6), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "country", "category"),
        schema="retention",
    )
    op.create_index("ix_retention_whatsapp_rates_tenant_id", "whatsapp_rates", ["tenant_id"], schema="retention")
    for name, kind in _COLUMNS:
        op.add_column("messages", sa.Column(name, kind), schema="retention")


def downgrade() -> None:
    for name, _ in reversed(_COLUMNS):
        op.drop_column("messages", name, schema="retention")
    op.drop_table("whatsapp_rates", schema="retention")
