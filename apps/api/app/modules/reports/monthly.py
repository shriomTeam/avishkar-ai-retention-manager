"""The monthly report. A month is the month of the outreach, in the clinic's time zone: everything that followed
from a message or call is shown in the month it went out. Pure SQL, like the rest of this module.

Contacted: a text or email that was sent or delivered, or a call where the patient was reached. Demo-mode sends are
left out. Every count is of different patients.
"""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings

CHANNELS = ("whatsapp", "telephone", "planity", "unknown")

_CONTACTS = """contacts AS (
    SELECT x.id AS action_id, x.patient_id, x.sent_at
    FROM retention.actions x
    WHERE x.tenant_id = :t AND x.sent_at >= :s AND x.sent_at < :e
      AND (EXISTS (SELECT 1 FROM retention.messages m
                   WHERE m.action_id = x.id AND m.direction = 'out' AND m.status IN ('sent', 'delivered'))
           OR (x.channel = 'call' AND x.call_outcome IN ('reached', 'booked', 'declined')))
      AND NOT EXISTS (SELECT 1 FROM retention.audit_events d
                      WHERE d.action_id = x.id AND d.event_type = 'message_sent'
                        AND d.summary LIKE '%demo contact (demo mode)'))"""


def month_bounds(month: str, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """"2026-11" -> the first instant of November and of December, on the clinic's clock."""
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=tz)
    return start, (start + timedelta(days=32)).replace(day=1)


def clinic(db: Session, tenant_id: uuid.UUID) -> tuple[ZoneInfo, int, str]:
    """(time zone, attribution window in days, currency) of the clinic."""
    row = db.execute(text("""SELECT timezone, settings->>'attribution_days' AS days, settings->>'currency' AS currency
                             FROM retention.tenants WHERE id = :t"""), {"t": tenant_id}).one()
    return ZoneInfo(row.timezone), int(row.days or get_settings().attribution_days), row.currency or "USD"


def monthly(db: Session, tenant_id: uuid.UUID, month: str | None = None, now: datetime | None = None) -> dict:
    db.flush()
    now = now or datetime.now(timezone.utc)
    tz, days, currency = clinic(db, tenant_id)
    month = month or now.astimezone(tz).strftime("%Y-%m")
    start, end = month_bounds(month, tz)
    p = {"t": tenant_id, "s": start, "e": end, "days": days, "tz": str(tz)}

    reach = db.execute(text(f"""WITH {_CONTACTS},
        replies AS (
            SELECT c.patient_id, m.sentiment FROM contacts c
            JOIN retention.messages m ON m.tenant_id = :t AND m.patient_id = c.patient_id AND m.direction = 'in'
             AND m.created_at > c.sent_at AND m.created_at < c.sent_at + make_interval(days => :days))
        SELECT (SELECT COUNT(DISTINCT patient_id) FROM contacts) AS contacted,
               (SELECT COUNT(DISTINCT patient_id) FROM replies) AS replied,
               (SELECT COUNT(DISTINCT patient_id) FROM replies WHERE sentiment = 'positive') AS positive"""), p).one()

    # The attributed bookings whose outreach was in this month. Cancelled and no-show ones are not bookings.
    rows = db.execute(text(f"""WITH {_CONTACTS}
        SELECT a.id, a.patient_id, a.status, a.start_at, COALESCE(a.booking_channel, 'unknown') AS channel,
               COALESCE(a.price, catalog.price) AS price
        FROM retention.outcomes o
        JOIN retention.actions x ON x.id = o.action_id AND x.sent_at >= :s AND x.sent_at < :e
        JOIN retention.appointments a ON a.id = o.appointment_id AND a.status IN ('booked', 'closed')
        LEFT JOIN LATERAL (
            SELECT MIN(c.price) AS price FROM retention.catalog_services c
            WHERE c.tenant_id = :t AND c.active AND c.price > 0
              AND lower(btrim(c.name)) = lower(btrim(a.service_name))) catalog ON true
        WHERE o.tenant_id = :t AND o.patient_id IN (SELECT patient_id FROM contacts)
        ORDER BY a.start_at, a.id"""), p).mappings().all()

    # Visit-day sales: what the same patient paid on the day of an attributed visit. Each sale counts once.
    sales = db.execute(text("""
        SELECT s.id, a.id AS appointment_id, s.total
        FROM retention.outcomes o
        JOIN retention.actions x ON x.id = o.action_id AND x.sent_at >= :s AND x.sent_at < :e
        JOIN retention.appointments a ON a.id = o.appointment_id AND a.status = 'closed'
        JOIN retention.sales s ON s.tenant_id = :t AND s.patient_id = a.patient_id AND s.status = 'closed'
         AND (s.sold_at AT TIME ZONE :tz)::date = (a.start_at AT TIME ZONE :tz)::date
        WHERE o.tenant_id = :t
        ORDER BY a.start_at, a.id"""), p).all()
    has_sales = db.scalar(text("SELECT EXISTS (SELECT 1 FROM retention.sales WHERE tenant_id = :t)"), p)

    possible = db.scalar(text(f"""WITH {_CONTACTS}
        SELECT COUNT(DISTINCT c.patient_id) FROM contacts c
        JOIN retention.appointments a ON a.tenant_id = :t AND a.patient_id = c.patient_id AND a.booked_at IS NULL
         AND a.status IN ('booked', 'closed') AND a.first_seen_at > c.sent_at
         AND a.first_seen_at < c.sent_at + make_interval(days => :days)"""), p)

    channel_of = {r["id"]: r["channel"] if r["channel"] in CHANNELS else "unknown" for r in rows}
    actual = {c: Decimal(0) for c in CHANNELS}
    counted_sales, visits_with_sale = set(), set()
    for sale_id, appointment_id, total in sales:
        if appointment_id not in channel_of:
            continue
        visits_with_sale.add(appointment_id)
        if sale_id not in counted_sales:
            counted_sales.add(sale_id)
            actual[channel_of[appointment_id]] += total

    def figures(picked: list, sale_total: Decimal) -> dict:
        return {
            "booked": len({r["patient_id"] for r in picked}),
            "returned": len({r["patient_id"] for r in picked if r["status"] == "closed"}),
            "bookings": len(picked),
            "estimated_revenue": float(sum((r["price"] for r in picked if r["price"] is not None), Decimal(0))),
            "no_price": sum(1 for r in picked if r["price"] is None),
            "visit_day_sales": float(sale_total) if has_sales else None,  # None: no sales uploaded, not zero
        }

    last_day = (end + timedelta(days=days)).astimezone(tz)
    return {
        "month": month, "currency": currency, "attribution_days": days,
        "updating": now < end + timedelta(days=days),  # a booking made now could still count for this month
        "final_on": last_day.date().isoformat(),
        "contacted": reach.contacted, "replied": reach.replied, "positive": reach.positive,
        **figures(rows, sum(actual.values(), Decimal(0))),
        "visits_with_sale": len(visits_with_sale),
        "upcoming": sum(1 for r in rows if r["status"] == "booked" and r["start_at"] > now),
        "possible_bookings": possible,
        "by_channel": [{"channel": c, **figures([r for r in rows if channel_of[r["id"]] == c], actual[c])} for c in CHANNELS],
    }
