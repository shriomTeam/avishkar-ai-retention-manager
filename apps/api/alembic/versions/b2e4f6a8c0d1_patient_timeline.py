"""The patient timeline: once-only events, reply sentiment and booking channel. History is filled from existing rows.

The backfill only inserts into audit_events (the table refuses edits and deletes), so a downgrade leaves those
events in place.

Revision ID: b2e4f6a8c0d1
Revises: a1b2c3d4e5f7
"""

import sqlalchemy as sa

from alembic import op

revision = "b2e4f6a8c0d1"
down_revision = "a1b2c3d4e5f7"
branch_labels = None
depends_on = None

_INSERT = """INSERT INTO retention.audit_events
    (tenant_id, ts, actor_type, event_type, status, summary, patient_id, action_id, meta, dedupe_key)
"""


def _events(event_type: str, summary: str, ts: str, meta: str, key: str, source: str, action: str = "NULL::uuid") -> str:
    return (f"{_INSERT} SELECT tenant_id, {ts}, 'system', '{event_type}', 'done', '{summary}', {meta[0]}, {action}, "
            f"{meta[1]}, {key} FROM retention.{source} ON CONFLICT (tenant_id, dedupe_key) DO NOTHING")


def upgrade() -> None:
    op.add_column("audit_events", sa.Column("dedupe_key", sa.String(120)), schema="retention")
    op.create_unique_constraint("uq_audit_events_dedupe", "audit_events", ["tenant_id", "dedupe_key"], schema="retention")
    op.add_column("messages", sa.Column("sentiment", sa.String(16)), schema="retention")
    op.add_column("appointments", sa.Column("booking_channel", sa.String(16)), schema="retention")
    op.add_column("appointments", sa.Column("booking_channel_by", sa.String(8)), schema="retention")

    # Sentiment so far lived only on the audit event written when the reply was read, shortly after it arrived.
    op.execute("""UPDATE retention.messages m SET sentiment = (
        SELECT e.meta->>'sentiment' FROM retention.audit_events e
        WHERE e.tenant_id = m.tenant_id AND e.patient_id = m.patient_id AND e.event_type = 'reply_received'
          AND e.meta->>'sentiment' IS NOT NULL AND e.ts >= m.created_at AND e.ts < m.created_at + interval '10 minutes'
        ORDER BY e.ts LIMIT 1)
        WHERE m.direction = 'in'""")

    message = ("patient_id", "jsonb_build_object('message_id', id)")
    op.execute(_events("reply", "Reply received", "created_at", message, "'reply:' || id",
                       "messages WHERE direction = 'in'"))
    op.execute(_events("delivered", "Message delivered", "COALESCE(updated_at, created_at)", message,
                       "'delivered:' || id", "messages WHERE direction = 'out' AND status = 'delivered'", "action_id"))
    for channel in ("sms", "email"):
        op.execute(_events("opt_out", "Opted out", f"{channel}_opted_out_at",
                           ("id", f"jsonb_build_object('channel', '{channel}')"), f"'optout:{channel}:' || id",
                           f"patients WHERE {channel}_opted_out_at IS NOT NULL"))
    appt = ("patient_id", "jsonb_build_object('appointment_id', id)")
    dated = ("patient_id", "jsonb_build_object('appointment_id', id, 'at', start_at)")
    undated = ("patient_id", "jsonb_build_object('appointment_id', id, 'date_unknown', true)")
    op.execute(_events("booked", "Booking", "COALESCE(booked_at, first_seen_at, start_at)", appt, "'booked:' || id",
                       "appointments WHERE booked_at IS NOT NULL OR status = 'booked'"))
    once = "':' || id"
    op.execute(_events("visit", "Visit", "start_at", dated,
                       "'visit:' || id || ':' || floor(extract(epoch FROM start_at))::bigint",
                       "appointments WHERE status = 'closed'"))
    op.execute(_events("no_show", "Did not come", "start_at", dated, f"'noshow' || {once}",
                       "appointments WHERE status = 'no_show'"))
    op.execute(_events("booking_cancelled", "Booking cancelled", "start_at", undated, f"'cancelled' || {once}",
                       "appointments WHERE status = 'cancelled'"))


def downgrade() -> None:
    op.drop_column("appointments", "booking_channel_by", schema="retention")
    op.drop_column("appointments", "booking_channel", schema="retention")
    op.drop_column("messages", "sentiment", schema="retention")
    op.drop_constraint("uq_audit_events_dedupe", "audit_events", schema="retention")
    op.drop_column("audit_events", "dedupe_key", schema="retention")
