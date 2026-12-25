"""Approved message templates, do-not-contact list, and the template behind each card

Revision ID: a7d4e9b2c6f1
Revises: f6c1a8d3e2b7
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a7d4e9b2c6f1"
down_revision = "f6c1a8d3e2b7"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
S = "retention"


def upgrade() -> None:
    op.create_table(
        "message_templates",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("family_id", UUID, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("tenant_id", UUID, sa.ForeignKey("retention.tenants.id"), nullable=True),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("channel", sa.String(8), nullable=False),
        sa.Column("language", sa.String(4), nullable=False),
        sa.Column("level", sa.SmallInteger(), nullable=False),
        sa.Column("segment_key", sa.String(80), nullable=False),
        sa.Column("variant", sa.String(2), nullable=False),
        sa.Column("subject", sa.String(120), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("required_slots", postgresql.JSONB(), nullable=False),
        sa.Column("tags", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("source", sa.String(12), nullable=False),
        sa.Column("job_id", UUID, nullable=True),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("reviewed_by", sa.String(320), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reject_reason", sa.String(300), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("family_id", "version"),
        schema=S,
    )
    op.create_index("ix_retention_message_templates_family_id", "message_templates", ["family_id"], schema=S)
    op.create_index("ix_message_templates_pick", "message_templates",
                    ["status", "purpose", "channel", "language", "segment_key"], schema=S)
    op.create_table(
        "template_jobs",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("level", sa.SmallInteger(), nullable=False),
        sa.Column("segment_key", sa.String(80), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("prompt", postgresql.JSONB(), nullable=False),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("kept", sa.Integer(), nullable=False),
        sa.Column("dropped", postgresql.JSONB(), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        schema=S,
    )
    op.create_table(
        "suppressions",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("tenant_id", UUID, sa.ForeignKey("retention.tenants.id"), nullable=False),
        sa.Column("patient_id", UUID, sa.ForeignKey("retention.patients.id"), nullable=False),
        sa.Column("reason", sa.String(16), nullable=False),
        sa.Column("until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("lifted_at", sa.DateTime(timezone=True), nullable=True),
        schema=S,
    )
    op.create_index("ix_retention_suppressions_tenant_id", "suppressions", ["tenant_id"], schema=S)
    op.create_index("ix_retention_suppressions_patient_id", "suppressions", ["patient_id"], schema=S)
    op.add_column("actions", sa.Column("template_id", UUID, nullable=True), schema=S)
    op.add_column("actions", sa.Column("template_level", sa.SmallInteger(), nullable=True), schema=S)
    op.create_index("ix_retention_actions_template_id", "actions", ["template_id"], schema=S)


def downgrade() -> None:
    op.drop_index("ix_retention_actions_template_id", "actions", schema=S)
    op.drop_column("actions", "template_level", schema=S)
    op.drop_column("actions", "template_id", schema=S)
    op.drop_table("suppressions", schema=S)
    op.drop_table("template_jobs", schema=S)
    op.drop_table("message_templates", schema=S)
