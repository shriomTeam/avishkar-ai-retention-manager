"""Reports are a read model: SQL over the shared tables. This module never imports other modules' code."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

ATTRIBUTION_DAYS = 14

KIND_LABELS = {
    "reactivation": "Dormant reactivation", "recall": "Treatment-cycle recall",
    "package_expiry": "Package expiration recovery", "service_recovery": "Service recovery calls",
    "nurture_thanks": "Nurture: thank-you", "nurture_reminder": "Nurture: treatment due",
    "nurture_followup": "Nurture: follow-up", "nurture_call": "Nurture: rebooking call",
}


def attribute_outcomes(db: Session, tenant_id: uuid.UUID) -> int:
    """Link bookings to the outreach that came before them (same patient, within 14 days), then fill revenue."""
    db.flush()  # raw SQL below must see pending changes
    res = db.execute(text("""
        INSERT INTO retention.outcomes (id, tenant_id, action_id, patient_id, appointment_id, action_kind,
                                        service_name, provider_name, booked_at, revenue, created_at)
        SELECT gen_random_uuid(), a.tenant_id, act.id, a.patient_id, a.id, act.kind, a.service_name,
               a.provider_name, COALESCE(a.booked_at, a.start_at), 0, now()
        FROM retention.appointments a
        JOIN LATERAL (
            SELECT x.id, x.kind FROM retention.actions x
            WHERE x.tenant_id = a.tenant_id AND x.patient_id = a.patient_id AND x.sent_at IS NOT NULL
              AND x.sent_at <= COALESCE(a.booked_at, a.start_at)
              AND COALESCE(a.booked_at, a.start_at) < x.sent_at + make_interval(days => :days)
            ORDER BY x.sent_at DESC LIMIT 1) act ON true
        WHERE a.tenant_id = :t AND a.status IN ('booked', 'closed')
        ON CONFLICT (appointment_id) DO NOTHING
    """), {"t": tenant_id, "days": ATTRIBUTION_DAYS})
    db.execute(text("""
        UPDATE retention.outcomes o SET revenue = COALESCE(a.price, 0)
        FROM retention.appointments a
        WHERE o.appointment_id = a.id AND a.status = 'closed' AND o.tenant_id = :t
    """), {"t": tenant_id})
    return res.rowcount or 0


def revenue_between(db: Session, tenant_id: uuid.UUID, start: datetime, end: datetime) -> tuple[Decimal, int]:
    row = db.execute(text("""
        SELECT COALESCE(SUM(revenue), 0), COUNT(*) FROM retention.outcomes
        WHERE tenant_id = :t AND booked_at >= :s AND booked_at < :e
    """), {"t": tenant_id, "s": start, "e": end}).one()
    return Decimal(row[0]), int(row[1])


def recovered_patients(db: Session, tenant_id: uuid.UUID, start: datetime, end: datetime) -> tuple[int, Decimal]:
    row = db.execute(text("""
        SELECT COUNT(DISTINCT patient_id), COALESCE(SUM(revenue), 0) FROM retention.outcomes
        WHERE tenant_id = :t AND booked_at >= :s AND booked_at < :e
    """), {"t": tenant_id, "s": start, "e": end}).one()
    return int(row[0]), Decimal(row[1])


def summary(db: Session, tenant_id: uuid.UUID, days: int = 30, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    start, prev_start = now - timedelta(days=days), now - timedelta(days=2 * days)
    p = {"t": tenant_id, "s": start, "e": now, "ps": prev_start}

    rec, rev = recovered_patients(db, tenant_id, start, now)
    prev_rec, prev_rev = recovered_patients(db, tenant_id, prev_start, start)
    _, bookings = revenue_between(db, tenant_id, start, now)

    sent = db.scalar(text("""SELECT COUNT(*) FROM retention.messages WHERE tenant_id=:t AND direction='out'
                             AND status IN ('sent','delivered') AND created_at >= :s AND created_at < :e"""), p) or 0
    # Reply rate counts patients, not messages: patients who wrote back, out of patients we texted. It can never pass 100%.
    reached, replied = db.execute(text("""
        WITH out_p AS (SELECT DISTINCT patient_id FROM retention.messages WHERE tenant_id=:t AND direction='out'
                       AND status IN ('sent','delivered') AND created_at >= :s AND created_at < :e),
             in_p AS (SELECT DISTINCT patient_id FROM retention.messages WHERE tenant_id=:t AND direction='in'
                      AND created_at >= :s AND created_at < :e)
        SELECT (SELECT COUNT(*) FROM out_p), (SELECT COUNT(*) FROM out_p JOIN in_p USING (patient_id))"""), p).one()

    weekly = []
    for i in range(5, -1, -1):
        w_end = now - timedelta(days=7 * i)
        _, n = revenue_between(db, tenant_id, w_end - timedelta(days=7), w_end)
        weekly.append({"label": "This week" if i == 0 else f"W-{i}", "value": n})

    def rows(sql: str):
        return [dict(r) for r in db.execute(text(sql), p).mappings()]

    by_kind = rows("""SELECT action_kind AS key, COALESCE(SUM(revenue),0) AS revenue FROM retention.outcomes
                      WHERE tenant_id=:t AND booked_at >= :s AND booked_at < :e GROUP BY 1 ORDER BY 2 DESC""")
    by_provider = rows("""SELECT COALESCE(provider_name,'Unattributed') AS name, COUNT(*) AS bookings FROM retention.outcomes
                          WHERE tenant_id=:t AND booked_at >= :s AND booked_at < :e GROUP BY 1 ORDER BY 2 DESC LIMIT 6""")
    by_treatment = rows("""SELECT service_name AS name, COUNT(DISTINCT patient_id) AS patients, COALESCE(SUM(revenue),0) AS revenue
                           FROM retention.outcomes WHERE tenant_id=:t AND booked_at >= :s AND booked_at < :e
                           AND service_name <> '' GROUP BY 1 ORDER BY 3 DESC LIMIT 6""")

    q = db.execute(text("""
        SELECT COUNT(*) FILTER (WHERE approved_by IS NOT NULL AND NOT edited) AS as_drafted,
               COUNT(*) FILTER (WHERE approved_by IS NOT NULL AND edited) AS edited,
               COUNT(*) FILTER (WHERE status = 'skipped') AS skipped,
               COUNT(*) FILTER (WHERE source = 'reply') AS escalated,
               COUNT(*) AS total
        FROM retention.actions WHERE tenant_id=:t AND created_at >= :s AND created_at < :e
    """), p).one()
    reviewed = max(q.as_drafted + q.edited + q.skipped, 1)
    total = max(q.total, 1)
    pct = lambda n, d: round(100 * n / d)  # noqa: E731

    return {
        "days": days,
        "metrics": {
            "patients_recovered": rec, "patients_recovered_prev": prev_rec,
            "revenue_recovered": float(rev), "revenue_recovered_prev": float(prev_rev),
            "messages_sent": sent, "reply_rate": round(100 * replied / reached, 1) if reached else 0.0,
            "bookings": bookings, "msg_to_book_rate": round(100 * bookings / sent) if sent else 0,
        },
        "weekly_bookings": weekly,
        "revenue_by_action": [{"label": KIND_LABELS.get(r["key"], r["key"]), "revenue": float(r["revenue"])} for r in by_kind],
        "by_provider": [{"name": r["name"], "bookings": r["bookings"]} for r in by_provider],
        "by_treatment": [{"name": r["name"], "patients": r["patients"], "revenue": float(r["revenue"])} for r in by_treatment],
        "message_quality": {
            "approved_as_drafted": pct(q.as_drafted, reviewed), "edited": pct(q.edited, reviewed),
            "skipped": pct(q.skipped, reviewed), "escalated": pct(q.escalated, total),
        },
    }
