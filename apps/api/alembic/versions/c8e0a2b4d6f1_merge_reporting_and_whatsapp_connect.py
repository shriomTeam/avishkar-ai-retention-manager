"""Join the two branches of migrations: retention reporting, and WhatsApp Connect.

Reporting ended at a7c9e1f3b5d8 and WhatsApp Connect (on main) at a3e5c7d9b1f2. They touch different tables. A merge
revision, rather than moving one branch behind the other, upgrades a database that already has either one.

Revision ID: c8e0a2b4d6f1
Revises: a7c9e1f3b5d8, a3e5c7d9b1f2
"""

revision = "c8e0a2b4d6f1"
down_revision = ("a7c9e1f3b5d8", "a3e5c7d9b1f2")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
