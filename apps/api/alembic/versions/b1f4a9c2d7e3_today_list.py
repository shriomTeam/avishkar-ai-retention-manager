"""Today list: card score and reason, contacted/booked/skipped tracking, per-day fill state

Revision ID: b1f4a9c2d7e3
Revises: a8f1c3d5e7b9
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "b1f4a9c2d7e3"
down_revision = "a8f1c3d5e7b9"
branch_labels = None
depends_on = None

NEW = [
    sa.Column("score", sa.Integer()),
    sa.Column("reason", sa.Text(), nullable=False, server_default=""),
    sa.Column("listed_on", sa.Date()),
    sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("attempted_at", sa.DateTime(timezone=True)),
    sa.Column("booked_at", sa.DateTime(timezone=True)),
    sa.Column("skip_reason", sa.String(24)),
    sa.Column("restored_at", sa.DateTime(timezone=True)),
]


def upgrade() -> None:
    for c in NEW:
        op.add_column("actions", c, schema="retention")
    op.create_table(
        "today_state",
        sa.Column("tenant_id", pg.UUID(as_uuid=True), sa.ForeignKey("retention.tenants.id"), primary_key=True),
        sa.Column("day", sa.Date()),
        sa.Column("filled", sa.Integer(), nullable=False, server_default="0"),
        schema="retention",
    )


def downgrade() -> None:
    op.drop_table("today_state", schema="retention")
    for c in reversed(NEW):
        op.drop_column("actions", c.name, schema="retention")
