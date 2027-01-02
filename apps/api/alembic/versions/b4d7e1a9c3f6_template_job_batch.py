"""Template requests sent together in one AI call

Revision ID: b4d7e1a9c3f6
Revises: a2c6e9d4b7f1
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "b4d7e1a9c3f6"
down_revision = "a2c6e9d4b7f1"
branch_labels = None
depends_on = None

SCHEMA = "retention"


def upgrade() -> None:
    op.add_column("template_jobs", sa.Column("batch_id", postgresql.UUID(as_uuid=True), nullable=True), schema=SCHEMA)


def downgrade() -> None:
    op.drop_column("template_jobs", "batch_id", schema=SCHEMA)
