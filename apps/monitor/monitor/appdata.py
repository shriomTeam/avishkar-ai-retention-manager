"""Read-only questions about the app's own tables (schema "retention"). Counts and clinic names only: this module
never selects a patient field or a message body."""

from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session


def clinics(db: Session) -> dict[str, str]:
    return {str(r.id): r.name for r in db.execute(text("select id, name from retention.tenants order by name"))}


def _scope(tenant_id: str | None, column: str = "tenant_id") -> str:
    return f" and {column} = cast(:tenant as uuid)" if tenant_id else ""


def whatsapp_broken(db: Session, now: datetime) -> dict[str, tuple[str, str | None]]:
    """{clinic id: (state, error code)} for WhatsApp numbers that cannot send. A number a person disconnected is not a problem."""
    rows = db.execute(text("""
        select tenant_id, case when status = 'connected' then 'needs_reconnect' else status end state, last_error
        from retention.whatsapp_accounts
        where status in ('needs_attention', 'needs_reconnect')
           or (status = 'connected' and token_expires_at <= :now)"""), {"now": now})
    return {str(r.tenant_id): (r.state, r.last_error) for r in rows}


def failed_messages(db: Session, channel: str, since: datetime) -> dict[str, int]:
    rows = db.execute(text("""
        select tenant_id, count(*) n from retention.messages
        where direction = 'out' and status = 'failed' and channel = :channel and coalesce(updated_at, created_at) >= :since
        group by tenant_id"""), {"channel": channel, "since": since})
    return {str(r.tenant_id): r.n for r in rows}


# Work that should have happened by now. A send held for quiet hours has a later run_at, so it is not late.
STUCK = {
    "late_sends": """
        select a.tenant_id, count(distinct a.id) n from retention.actions a
        left join retention.outbox o on o.action_id = a.id and o.kind = 'send'
        where a.status = 'approved' and a.channel in ('sms', 'email', 'whatsapp') and coalesce(o.run_at, a.approved_at) < :before
        group by a.tenant_id""",
    "ai_stuck": """
        select tenant_id, count(*) n from retention.actions
        where status = 'pending_ai' and created_at < :before group by tenant_id""",
    "replies_stuck": """
        select tenant_id, count(*) n from retention.messages
        where direction = 'in' and status = 'received' and created_at < :before group by tenant_id""",
}


def stuck(db: Session, kind: str, now: datetime, minutes: int) -> dict[str, int]:
    rows = db.execute(text(STUCK[kind]), {"before": now - timedelta(minutes=minutes)})
    return {str(r.tenant_id): r.n for r in rows}


def message_totals(db: Session, since: datetime, tenant_id: str | None) -> dict:
    """{channel: {queued, sent, delivered, failed}} for outgoing, and the number of replies received."""
    params = {"since": since, "tenant": tenant_id}
    out = {c: {"queued": 0, "sent": 0, "delivered": 0, "failed": 0} for c in ("sms", "email", "whatsapp")}
    rows = db.execute(text(f"""
        select channel, status, count(*) n from retention.messages
        where direction = 'out' and created_at >= :since{_scope(tenant_id)} group by channel, status"""), params)
    for r in rows:
        if r.channel in out and r.status in out[r.channel]:
            out[r.channel][r.status] = r.n
    received = db.scalar(text(f"""
        select count(*) from retention.messages
        where direction = 'in' and created_at >= :since{_scope(tenant_id)}"""), params)
    return {"channels": out, "replies": received or 0}


def message_series(db: Session, since: datetime, now: datetime, bucket: str, tenant_id: str | None) -> list[dict]:
    """Outgoing messages per hour or per day, with empty buckets filled with zero."""
    step = "1 hour" if bucket == "hour" else "1 day"
    rows = db.execute(text(f"""
        with b as (select generate_series(date_trunc(:bucket, cast(:since as timestamptz), 'UTC'),
                                          date_trunc(:bucket, cast(:now as timestamptz), 'UTC'),
                                          cast(:step as interval)) at),
        m as (select date_trunc(:bucket, created_at, 'UTC') at,
                     count(*) filter (where status in ('sent', 'delivered')) sent,
                     count(*) filter (where status = 'failed') failed,
                     count(*) filter (where status = 'queued') queued
              from retention.messages where direction = 'out' and created_at >= :since{_scope(tenant_id)} group by 1)
        select b.at, coalesce(m.sent, 0) sent, coalesce(m.failed, 0) failed, coalesce(m.queued, 0) queued
        from b left join m using (at) order by b.at"""),
        {"bucket": bucket, "since": since, "now": now, "step": step, "tenant": tenant_id})
    return [{"t": r.at.isoformat(), "sent": r.sent, "failed": r.failed, "queued": r.queued} for r in rows]


def ai_and_replies(db: Session, since: datetime, tenant_id: str | None) -> dict:
    row = db.execute(text(f"""
        select count(*) filter (where ai_model is not null and created_at >= :since) drafts,
               count(*) filter (where ai_fallback and created_at >= :since) fallbacks,
               count(*) filter (where status = 'awaiting_approval') awaiting,
               count(*) filter (where status = 'awaiting_approval' and source = 'reply') replies_awaiting,
               count(*) filter (where status = 'pending_ai') writing
        from retention.actions where true{_scope(tenant_id)}"""), {"since": since, "tenant": tenant_id}).one()
    return dict(row._mapping)


def connections(db: Session, tenant_id: str | None) -> list[dict]:
    rows = db.execute(text(f"""
        select c.provider, c.status, c.last_synced_at, t.name clinic from retention.connections c
        join retention.tenants t on t.id = c.tenant_id where c.status <> 'disconnected'{_scope(tenant_id, 'c.tenant_id')}
        order by t.name, c.provider"""), {"tenant": tenant_id})
    return [{"provider": r.provider, "status": r.status, "clinic": r.clinic,
             "last_synced_at": r.last_synced_at.isoformat() if r.last_synced_at else None} for r in rows]


def clinic_rows(db: Session, since: datetime) -> list[dict]:
    rows = db.execute(text("""
        select t.id, t.name,
          count(m.id) filter (where m.direction = 'out' and m.status in ('sent', 'delivered')) sent,
          count(m.id) filter (where m.direction = 'out' and m.status = 'failed') failed,
          count(m.id) filter (where m.direction = 'in') replies
        from retention.tenants t left join retention.messages m on m.tenant_id = t.id and m.created_at >= :since
        group by t.id, t.name order by t.name"""), {"since": since})
    return [{"id": str(r.id), "name": r.name, "sent": r.sent, "failed": r.failed, "replies": r.replies} for r in rows]
