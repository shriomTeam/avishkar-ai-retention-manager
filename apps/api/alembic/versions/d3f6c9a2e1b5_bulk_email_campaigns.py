"""Bulk email campaigns: the campaign record, and a campaign id on each card

Revision ID: d3f6c9a2e1b5
Revises: c2e5b8d1f9a4
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "d3f6c9a2e1b5"
down_revision = "c2e5b8d1f9a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "campaigns",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("retention.tenants.id"), nullable=False, index=True),
        sa.Column("request_id", pg.UUID(as_uuid=True), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_html", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("recipients", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("excluded", pg.JSONB(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("tenant_id", "request_id"),
        schema="retention",
    )
    op.add_column("actions", sa.Column("campaign_id", pg.UUID(as_uuid=True)), schema="retention")
    op.create_index("ix_retention_actions_campaign_id", "actions", ["campaign_id"], schema="retention")


def downgrade() -> None:
    op.drop_index("ix_retention_actions_campaign_id", table_name="actions", schema="retention")
    op.drop_column("actions", "campaign_id", schema="retention")
    op.drop_table("campaigns", schema="retention")
