"""What staff did with each suggested message: sent as written, changed or swapped

Revision ID: d6b2c8f4e1a7
Revises: e2b8d5f1a3c9
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d6b2c8f4e1a7"
down_revision = "e2b8d5f1a3c9"
branch_labels = None
depends_on = None

S = "retention"


def upgrade() -> None:
    # Clinic owners named their criteria on a page that said "Only your team sees the name". Avishkar's admins see this page
    # now, so those names go. The page then describes the conditions. A downgrade cannot bring them back.
    op.execute("update retention.template_criteria set name = '' where name <> ''")
    op.create_table(
        "message_feedback",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{S}.tenants.id"), nullable=False),
        sa.Column("action_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(f"{S}.actions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("template_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(12)),
        sa.Column("subject", sa.String(200)),
        sa.Column("body", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("action_id", "template_id"),
        schema=S,
    )
    op.create_index("ix_retention_message_feedback_tenant_id", "message_feedback", ["tenant_id"], schema=S)
    op.create_index("ix_retention_message_feedback_template_id", "message_feedback", ["template_id"], schema=S)


def downgrade() -> None:
    op.drop_table("message_feedback", schema=S)
