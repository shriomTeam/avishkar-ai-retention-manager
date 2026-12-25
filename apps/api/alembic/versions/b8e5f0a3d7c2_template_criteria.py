"""Every clinic has its own message templates, and criteria: which patients a group of them is for

Revision ID: b8e5f0a3d7c2
Revises: a7d4e9b2c6f1
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "b8e5f0a3d7c2"
down_revision = "a7d4e9b2c6f1"
branch_labels = None
depends_on = None

S = "retention"


def upgrade() -> None:
    uid = postgresql.UUID(as_uuid=True)
    # The first draft of this feature had one pool for every clinic. It was never deployed, and a message without a
    # clinic has no owner to approve it, so those rows go. Clinics add the starters again with one button.
    op.execute("delete from retention.message_templates where tenant_id is null")
    op.execute("delete from retention.template_jobs")
    op.alter_column("message_templates", "tenant_id", nullable=False, schema=S)
    op.drop_index("ix_message_templates_pick", "message_templates", schema=S)
    op.create_index("ix_message_templates_pick", "message_templates",
                    ["tenant_id", "status", "purpose", "channel", "language", "segment_key"], schema=S)
    op.add_column("template_jobs", sa.Column("tenant_id", uid, sa.ForeignKey("retention.tenants.id"), nullable=False), schema=S)
    op.create_index("ix_retention_template_jobs_tenant_id", "template_jobs", ["tenant_id"], schema=S)
    op.create_table(
        "template_criteria",
        sa.Column("id", uid, primary_key=True),
        sa.Column("tenant_id", uid, sa.ForeignKey("retention.tenants.id"), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("level", sa.SmallInteger(), nullable=False),
        sa.Column("segment_key", sa.String(80), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("created_by", sa.String(320), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "purpose", "segment_key"),
        schema=S,
    )
    # Every template that exists already belongs to a set of criteria.
    op.execute("""
        insert into retention.template_criteria (id, tenant_id, purpose, level, segment_key, name, created_by)
        select gen_random_uuid(), tenant_id, purpose, level, segment_key, '', min(created_by)
        from retention.message_templates group by tenant_id, purpose, level, segment_key""")


def downgrade() -> None:
    op.drop_table("template_criteria", schema=S)
    op.drop_index("ix_retention_template_jobs_tenant_id", "template_jobs", schema=S)
    op.drop_column("template_jobs", "tenant_id", schema=S)
    op.drop_index("ix_message_templates_pick", "message_templates", schema=S)
    op.create_index("ix_message_templates_pick", "message_templates",
                    ["status", "purpose", "channel", "language", "segment_key"], schema=S)
    op.alter_column("message_templates", "tenant_id", nullable=True, schema=S)
