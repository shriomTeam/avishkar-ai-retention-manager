"""Sign-in sessions kept on the server: idle timeout and a real logout

Revision ID: e2b8d5f1a3c9
Revises: d1a7c4e9f2b8
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "e2b8d5f1a3c9"
down_revision = "d1a7c4e9f2b8"
branch_labels = None
depends_on = None

SCHEMA = "retention"


def upgrade() -> None:
    op.create_table(
        "sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("admin_email", sa.String(320), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    op.create_index("ix_retention_sessions_user_id", "sessions", ["user_id"], schema=SCHEMA)
    op.create_index("ix_retention_sessions_admin_email", "sessions", ["admin_email"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_table("sessions", schema=SCHEMA)
