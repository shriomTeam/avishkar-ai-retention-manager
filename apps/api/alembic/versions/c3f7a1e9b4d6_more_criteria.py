"""More criteria for messages: the client's gender from the clinic's file, and room for longer segment keys

Revision ID: c3f7a1e9b4d6
Revises: b8e5f0a3d7c2
"""
import sqlalchemy as sa
from alembic import op

revision = "c3f7a1e9b4d6"
down_revision = "b8e5f0a3d7c2"
branch_labels = None
depends_on = None

S = "retention"
KEYS = ("message_templates", "template_criteria", "template_jobs")


def upgrade() -> None:
    op.add_column("patients", sa.Column("gender", sa.String(1), nullable=True), schema=S)
    for t in KEYS:
        op.alter_column(t, "segment_key", type_=sa.String(160), existing_type=sa.String(80), existing_nullable=False, schema=S)


def downgrade() -> None:
    # Criteria with the new conditions mean nothing to the older code, and their keys may not fit.
    op.execute("update retention.actions set template_id = null where template_id in "
               "(select id from retention.message_templates where segment_key ~ '=|^[sg]:')")
    for t in KEYS:
        op.execute(f"delete from retention.{t} where segment_key ~ '=|^[sg]:'")
        op.alter_column(t, "segment_key", type_=sa.String(80), existing_type=sa.String(160), existing_nullable=False, schema=S)
    op.drop_column("patients", "gender", schema=S)
