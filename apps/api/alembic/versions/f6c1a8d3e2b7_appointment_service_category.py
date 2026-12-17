"""appointments keep the export's service category (Planity "Categorie prestation"), which names the treatment

Revision ID: f6c1a8d3e2b7
Revises: b5d2e8f1c9a4
"""

import sqlalchemy as sa
from alembic import op

revision = "f6c1a8d3e2b7"
down_revision = "b5d2e8f1c9a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("appointments", sa.Column("service_category", sa.String(200), nullable=True), schema="retention")


def downgrade() -> None:
    op.drop_column("appointments", "service_category", schema="retention")
