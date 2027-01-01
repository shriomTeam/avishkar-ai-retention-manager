"""Who looked at a patient's record: an access log for the clinic's own staff and for Avishkar

The audit log records what happened to a clinic, and only changes. It cannot answer "who opened this patient's
record", which is the question a privileged-access review asks. This table answers it for both populations in one
place, so "who saw this patient" is one query and not a join across two logs.

No foreign key to tenants or users on purpose: the record must outlive a clinic that is deleted and a member of
staff who is removed, and keeps the clinic's name as it was.

Revision ID: b8d3f1a7c9e2
Revises: e2f7a9c4b6d1
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b8d3f1a7c9e2"
down_revision = "e2f7a9c4b6d1"
branch_labels = None
depends_on = None

S = "retention"


def upgrade() -> None:
    op.create_table(
        "access_log",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("clinic_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("actor_kind", sa.String(8), nullable=False),  # staff | platform
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("user_id", UUID(as_uuid=True)),  # the clinic user, where there is one
        sa.Column("kind", sa.String(8), nullable=False),  # read | change
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("route", sa.String(200), nullable=False, server_default=""),
        sa.Column("path", sa.String(300), nullable=False, server_default=""),
        sa.Column("patient_id", UUID(as_uuid=True)),
        sa.Column("session_id", UUID(as_uuid=True)),
        schema=S,
    )
    # The three questions asked of it: what did this clinic's people do, what did one person do, who saw this patient.
    op.create_index("ix_access_log_tenant_at", "access_log", ["tenant_id", sa.text("at DESC")], schema=S)
    op.create_index("ix_access_log_email_at", "access_log", ["email", sa.text("at DESC")], schema=S)
    op.create_index("ix_access_log_patient_at", "access_log", ["patient_id", sa.text("at DESC")], schema=S)
    op.create_index("ix_access_log_kind_at", "access_log", ["actor_kind", sa.text("at DESC")], schema=S)


def downgrade() -> None:
    op.drop_table("access_log", schema=S)
