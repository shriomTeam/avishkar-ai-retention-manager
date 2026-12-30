"""Join the two branches of migrations: retention reporting, and access control with template feedback.

Both started from c3f7a1e9b4d6 and touch different things. A merge revision, rather than moving one branch behind the
other, upgrades a database that already has either one.

Revision ID: a7c9e1f3b5d8
Revises: d4a6b8c0e2f3, d6b2c8f4e1a7
"""

revision = "a7c9e1f3b5d8"
down_revision = ("d4a6b8c0e2f3", "d6b2c8f4e1a7")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
