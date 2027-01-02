"""Weekly record of the Dormant recovery estimate, old and new, to check against what happened

Revision ID: b8e4d2f7c1a9
Revises: a2c6e9d4b7f1
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b8e4d2f7c1a9"
down_revision = "a2c6e9d4b7f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recovery_predictions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("day", sa.DateTime(timezone=True), nullable=False),
        sa.Column("industry", sa.String(length=16), nullable=False),
        sa.Column("shown", sa.String(length=8), nullable=False),
        sa.Column("dormant", sa.Integer(), nullable=False),
        sa.Column("rate", sa.Float(), nullable=False),
        sa.Column("new_value", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("new_low", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("new_high", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("new_returners", sa.Float(), nullable=False),
        sa.Column("legacy_value", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("legacy_returners", sa.Float(), nullable=False),
        sa.Column("patient_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["retention.tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "day"),
        schema="retention",
    )
    op.create_index("ix_retention_recovery_predictions_tenant_id", "recovery_predictions", ["tenant_id"],
                    schema="retention")


def downgrade() -> None:
    op.drop_index("ix_retention_recovery_predictions_tenant_id", table_name="recovery_predictions", schema="retention")
    op.drop_table("recovery_predictions", schema="retention")
