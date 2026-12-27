"""Anonymising a patient: a mark on the patient, hashes of who was erased, and no patient names in the audit log.

The audit log refuses edits. This migration alone switches that block off, removes names and provider error texts
from the old entries, and switches it on again, all in one transaction. A downgrade cannot bring the names back.

Revision ID: c3f5a7b9d1e2
Revises: b2e4f6a8c0d1
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "c3f5a7b9d1e2"
down_revision = "b2e4f6a8c0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("patients", sa.Column("anonymised_at", sa.DateTime(timezone=True)), schema="retention")
    op.create_table(
        "erased_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("retention.tenants.id"), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("retention.patients.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        schema="retention",
    )
    op.create_index("ix_erased_identities_digest", "erased_identities", ["tenant_id", "digest"], schema="retention")

    op.execute("ALTER TABLE retention.audit_events DISABLE TRIGGER audit_events_no_change")
    # Every entry about a patient that named them was written "Full Name - what happened".
    op.execute("UPDATE retention.audit_events SET summary = regexp_replace(summary, '^.* - ', '') "
               "WHERE patient_id IS NOT NULL AND summary LIKE '% - %'")
    op.execute("UPDATE retention.audit_events SET meta = meta - 'error' "
               "WHERE event_type IN ('delivery_failed', 'sync_failed') AND meta ? 'error'")
    op.execute("UPDATE retention.audit_events SET meta = meta - 'reason' "
               "WHERE event_type = 'send_failed' AND meta ? 'reason'")
    op.execute("ALTER TABLE retention.audit_events ENABLE TRIGGER audit_events_no_change")


def downgrade() -> None:
    op.drop_table("erased_identities", schema="retention")
    op.drop_column("patients", "anonymised_at", schema="retention")
