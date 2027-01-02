"""Reports are a read model: SQL over the shared tables. This module never imports other modules' code."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings

KIND_LABELS = {
    "reactivation": "Dormant reactivation", "recall": "Treatment-cycle recall",
    "package_expiry": "Package expiration recovery", "service_recovery": "Service recovery calls",
    "nurture_thanks": "Nurture: thank-you", "nurture_reminder": "Nurture: treatment due",
    "nurture_followup": "Nurture: follow-up", "nurture_call": "Nurture: rebooking call",
}


# A date with no time is stored as midnight in the clinic's zone: on the day of the send it counts as after it.
def _not_before_send(column: str) -> str:
    local = f"({column} AT TIME ZONE cfg.tz)"
    return (f"({column} >= x.sent_at OR ({local}::time = '00:00' "
            f"AND {local}::date = (x.sent_at AT TIME ZONE cfg.tz)::date))")


# An outreach `x` that really reached the patient: a text or email that was sent or delivered, or a call where they
# were reached. Demo-mode sends went to the demo contact. Both reports use this, so they agree.
REACHED = """(EXISTS (SELECT 1 FROM retention.messages m
                     WHERE m.tenant_id = x.tenant_id AND m.patient_id = x.patient_id AND m.action_id = x.id
                       AND m.direction = 'out' AND m.status IN ('sent', 'delivered'))
             OR (x.channel = 'call' AND x.call_outcome IN ('reached', 'booked', 'declined')))
      AND NOT EXISTS (SELECT 1 FROM retention.audit_events d
                      WHERE d.action_id = x.id AND d.event_type = 'message_sent'
                        AND d.summary LIKE '%demo contact (demo mode)')"""

# Our outreach to the appointment's patient that could have led to it: it reached them (see REACHED), before
# the visit, and with no upcoming appointment already on file at that moment. Used inside a LATERAL join on `a`.
_SENDS = f"""
    FROM retention.actions x
    WHERE x.tenant_id = a.tenant_id AND x.patient_id = a.patient_id AND x.sent_at IS NOT NULL
      AND {_not_before_send("a.start_at")}
      AND {REACHED}
      AND NOT EXISTS (SELECT 1 FROM retention.appointments f
                      WHERE f.tenant_id = a.tenant_id AND f.patient_id = a.patient_id AND f.status <> 'cancelled'
                        AND f.start_at > x.sent_at
                        AND CASE WHEN f.booked_at IS NOT NULL THEN NOT {_not_before_send("f.booked_at")}
                                 ELSE f.first_seen_at IS NULL OR f.first_seen_at <= x.sent_at END)
"""

_CONFIG = """cfg AS (SELECT id, timezone AS tz, COALESCE((settings->>'attribution_days')::int, :days) AS days
                    FROM retention.tenants WHERE id = :t)"""

# The stored results that count. A cancelled booking is never counted, even before the next recalculation removes it.
_COUNTED = """(SELECT o.* FROM retention.outcomes o JOIN retention.appointments a ON a.id = o.appointment_id
               WHERE a.status <> 'cancelled') AS outcomes"""

# Every booking that counts today, each credited to the latest outreach before it. `{scope}` narrows it to patients.
_BOOKINGS = f"""WITH {_CONFIG},
q AS (
    SELECT a.tenant_id, act.id AS action_id, a.patient_id, a.id AS appointment_id, act.kind AS action_kind,
           a.service_name, a.provider_name, a.booked_at,
           CASE WHEN a.status = 'closed' THEN COALESCE(a.price, 0) ELSE 0 END AS revenue
    FROM retention.appointments a
    JOIN cfg ON cfg.id = a.tenant_id
    JOIN LATERAL (
        SELECT x.id, x.kind {_SENDS}
          AND {_not_before_send("a.booked_at")}
          AND a.booked_at < x.sent_at + make_interval(days => cfg.days)
        ORDER BY x.sent_at DESC LIMIT 1) act ON true
    WHERE a.tenant_id = :t AND a.status IN ('booked', 'closed') AND a.booked_at IS NOT NULL {{scope}})
"""


def attribute_outcomes(db: Session, tenant_id: uuid.UUID, patient_ids: set[uuid.UUID] | None = None) -> int:
    """Rebuild the clinic's credited bookings from the data as it is now, so a cancellation, a corrected file or a new
    window takes effect. A booking counts when it was made within the window after our outreach and no appointment
    was already on file. `patient_ids` limits the work to some patients (a webhook changes a few at a time).
    Returns how many bookings are newly credited."""
    if patient_ids is not None and not patient_ids:
        return 0
    db.flush()  # raw SQL below must see pending changes
    p: dict = {"t": tenant_id, "days": get_settings().attribution_days}
    scope = stale = ""
    if patient_ids is not None:
        p["ids"] = list(patient_ids)
        scope = "AND a.patient_id = ANY(:ids)"
        # also a result left on an appointment that moved to one of these patients
        stale = """AND (patient_id = ANY(:ids) OR appointment_id IN (
                        SELECT id FROM retention.appointments WHERE tenant_id = :t AND patient_id = ANY(:ids)))"""
    bookings = _BOOKINGS.replace("{scope}", scope)
    db.execute(text(bookings + f"""
        DELETE FROM retention.outcomes
        WHERE tenant_id = :t AND appointment_id NOT IN (SELECT appointment_id FROM q) {stale}"""), p)
    count = text("SELECT COUNT(*) FROM retention.outcomes WHERE tenant_id = :t")
    before = db.scalar(count, p)
    db.execute(text(bookings + """
        INSERT INTO retention.outcomes (id, tenant_id, action_id, patient_id, appointment_id, action_kind,
                                        service_name, provider_name, booked_at, revenue, created_at)
        SELECT gen_random_uuid(), tenant_id, action_id, patient_id, appointment_id, action_kind,
               service_name, provider_name, booked_at, revenue, now() FROM q
        ON CONFLICT (appointment_id) DO UPDATE SET
            action_id = EXCLUDED.action_id, action_kind = EXCLUDED.action_kind, patient_id = EXCLUDED.patient_id,
            service_name = EXCLUDED.service_name, provider_name = EXCLUDED.provider_name,
            booked_at = EXCLUDED.booked_at, revenue = EXCLUDED.revenue"""), p)
    return db.scalar(count, p) - before


def possible_bookings(db: Session, tenant_id: uuid.UUID, start: datetime, end: datetime) -> int:
    """Patients with an appointment that first reached us within the window after our outreach, but with no booking
    date: it may or may not follow from the message, so it is never counted as a booking."""
    db.flush()
    return db.scalar(text(f"""WITH {_CONFIG}
        SELECT COUNT(DISTINCT a.patient_id)
        FROM retention.appointments a
        JOIN cfg ON cfg.id = a.tenant_id
        WHERE a.tenant_id = :t AND a.status IN ('booked', 'closed') AND a.booked_at IS NULL
          AND a.first_seen_at >= :s AND a.first_seen_at < :e
          AND EXISTS (SELECT 1 {_SENDS}
                        AND a.first_seen_at > x.sent_at
                        AND a.first_seen_at < x.sent_at + make_interval(days => cfg.days))"""),
        {"t": tenant_id, "days": get_settings().attribution_days, "s": start, "e": end}) or 0


def totals(db: Session, tenant_id: uuid.UUID) -> dict:
    """Everything stored so far (cancelled rows included), to compare before and after a recalculation."""
    row = db.execute(text("""SELECT COUNT(*), COUNT(DISTINCT patient_id), COALESCE(SUM(revenue), 0)
                             FROM retention.outcomes WHERE tenant_id = :t"""), {"t": tenant_id}).one()
    return {"bookings": row[0], "patients": row[1], "revenue": float(row[2])}


def revenue_between(db: Session, tenant_id: uuid.UUID, start: datetime, end: datetime) -> tuple[Decimal, int]:
    row = db.execute(text(f"""
        SELECT COALESCE(SUM(revenue), 0), COUNT(*) FROM {_COUNTED}
        WHERE tenant_id = :t AND booked_at >= :s AND booked_at < :e
    """), {"t": tenant_id, "s": start, "e": end}).one()
    return Decimal(row[0]), int(row[1])


def recovered_patients(db: Session, tenant_id: uuid.UUID, start: datetime, end: datetime) -> tuple[int, Decimal]:
    row = db.execute(text(f"""
        SELECT COUNT(DISTINCT patient_id), COALESCE(SUM(revenue), 0) FROM {_COUNTED}
        WHERE tenant_id = :t AND booked_at >= :s AND booked_at < :e
    """), {"t": tenant_id, "s": start, "e": end}).one()
    return int(row[0]), Decimal(row[1])


def reactivation_history(db: Session, tenant_id: uuid.UUID, now: datetime, days: int = 365) -> tuple[int, int]:
    """Dormant reactivation over the last `days`: (contacted, recovered), each counted once per patient.

    Contacted: patients whose reactivation outreach reached them (see REACHED), on any channel. Recovered: those of
    them with a counted booking credited to that outreach. Outreach whose attribution window is still open is left
    out, so a patient who may still book is not counted as not recovered."""
    row = db.execute(text(f"""
        WITH {_CONFIG},
        sent AS (SELECT DISTINCT x.id, x.patient_id FROM retention.actions x JOIN cfg ON cfg.id = x.tenant_id
                 WHERE x.tenant_id = :t AND x.kind = 'reactivation' AND x.sent_at IS NOT NULL
                   AND x.sent_at >= :s AND x.sent_at < :now - make_interval(days => cfg.days) AND {REACHED})
        SELECT (SELECT COUNT(DISTINCT patient_id) FROM sent),
               (SELECT COUNT(DISTINCT outcomes.patient_id) FROM {_COUNTED} JOIN sent ON sent.id = outcomes.action_id)
    """), {"t": tenant_id, "days": get_settings().attribution_days, "s": now - timedelta(days=days), "now": now}).one()
    return int(row[0]), int(row[1])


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

    by_kind = rows(f"""SELECT action_kind AS key, COALESCE(SUM(revenue),0) AS revenue FROM {_COUNTED}
                      WHERE tenant_id=:t AND booked_at >= :s AND booked_at < :e GROUP BY 1 ORDER BY 2 DESC""")
    by_provider = rows(f"""SELECT COALESCE(provider_name,'Unattributed') AS name, COUNT(*) AS bookings FROM {_COUNTED}
                          WHERE tenant_id=:t AND booked_at >= :s AND booked_at < :e GROUP BY 1 ORDER BY 2 DESC LIMIT 6""")
    by_treatment = rows(f"""SELECT service_name AS name, COUNT(DISTINCT patient_id) AS patients, COALESCE(SUM(revenue),0) AS revenue
                           FROM {_COUNTED} WHERE tenant_id=:t AND booked_at >= :s AND booked_at < :e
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
            "possible_bookings": possible_bookings(db, tenant_id, start, now),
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
