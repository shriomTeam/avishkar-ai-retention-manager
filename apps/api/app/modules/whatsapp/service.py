import uuid
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.modules import patients
from app.modules.tenancy import get_tenant
from app.modules.whatsapp.models import WhatsAppRate

CATEGORIES = ("marketing", "utility", "authentication", "service")
# Dialling codes that name one rate country. +1 and +7 cover several countries, so they are never guessed.
_DIALLING = {"33": "FR", "32": "BE", "41": "CH", "352": "LU", "377": "MC", "34": "ES", "39": "IT", "49": "DE",
             "44": "GB", "351": "PT", "31": "NL", "353": "IE", "43": "AT"}


def country_of(phone: str | None) -> str | None:
    if not phone or not phone.startswith("+"):
        return None
    return next((country for code, country in _DIALLING.items() if phone[1:].startswith(code)), None)


def set_rate(db: Session, tenant_id: uuid.UUID, country: str, category: str, currency: str, price: Decimal) -> WhatsAppRate:
    """Add a rate or change it. Messages already priced keep the rate they were priced with."""
    row = db.scalar(select(WhatsAppRate).where(
        WhatsAppRate.tenant_id == tenant_id, WhatsAppRate.country == country, WhatsAppRate.category == category))
    if row is None:
        row = WhatsAppRate(tenant_id=tenant_id, country=country, category=category)
        db.add(row)
    row.currency, row.price = currency, price
    db.flush()
    return row


def list_rates(db: Session, tenant_id: uuid.UUID) -> list[WhatsAppRate]:
    return list(db.scalars(select(WhatsAppRate).where(WhatsAppRate.tenant_id == tenant_id)
                           .order_by(WhatsAppRate.country, WhatsAppRate.category)))


def delete_rate(db: Session, tenant_id: uuid.UUID, rate_id: uuid.UUID) -> bool:
    row = db.get(WhatsAppRate, rate_id)
    if row is None or row.tenant_id != tenant_id:
        return False
    db.delete(row)
    db.flush()
    return True


def price_delivered(db: Session, msg, at: datetime) -> None:
    """A WhatsApp message was delivered: store the rate that applies now on the message itself. Once only.
    Without a country, a category or a matching rate the cost stays empty, which the report shows as unpriced."""
    if msg.channel != "whatsapp" or msg.direction != "out" or msg.wa_delivered_at is not None:
        return
    msg.wa_delivered_at = at
    if msg.wa_country is None:
        patient = patients.get_patient(db, msg.tenant_id, msg.patient_id)
        msg.wa_country = country_of(patient.phone if patient else None)
    rate = db.scalar(select(WhatsAppRate).where(
        WhatsAppRate.tenant_id == msg.tenant_id, WhatsAppRate.country == msg.wa_country,
        WhatsAppRate.category == msg.wa_category))
    if rate is not None:
        msg.wa_rate = msg.wa_cost = rate.price
        msg.wa_currency = rate.currency


def report(db: Session, tenant_id: uuid.UUID, month: str | None, now: datetime) -> dict:
    """Delivered messages and their cost, per day of delivery on the clinic's clock, and for the whole month."""
    db.flush()
    tz = get_tenant(db, tenant_id).timezone
    month = month or now.astimezone(ZoneInfo(tz)).strftime("%Y-%m")
    # Nothing to connect to yet: a clinic counts as connected once it has a WhatsApp message.
    connected = db.scalar(text("SELECT EXISTS (SELECT 1 FROM retention.messages WHERE tenant_id = :t "
                               "AND channel = 'whatsapp')"), {"t": tenant_id})
    out = {"month": month, "connected": connected, "days": [], "total": None}
    if not connected:
        return out  # no figures at all: zero would say messages were counted and cost nothing
    rows = db.execute(text("""
        SELECT to_char(wa_delivered_at AT TIME ZONE :tz, 'YYYY-MM-DD') AS day, wa_currency,
               COUNT(*) AS n, SUM(wa_cost) AS cost
        FROM retention.messages
        WHERE tenant_id = :t AND channel = 'whatsapp' AND direction = 'out' AND wa_delivered_at IS NOT NULL
          AND to_char(wa_delivered_at AT TIME ZONE :tz, 'YYYY-MM') = :m
        GROUP BY 1, 2 ORDER BY 1, 2"""), {"t": tenant_id, "tz": tz, "m": month}).all()

    def add(into: dict, row) -> None:
        into["messages"] += row.n
        if row.cost is None:
            into["unpriced"] += row.n
        else:  # currencies are never added together
            into["costs"][row.wa_currency] = float(Decimal(str(into["costs"].get(row.wa_currency, 0))) + row.cost)

    days: dict[str, dict] = {}
    total = {"messages": 0, "unpriced": 0, "costs": {}}
    for row in rows:
        add(days.setdefault(row.day, {"date": row.day, "messages": 0, "unpriced": 0, "costs": {}}), row)
        add(total, row)
    out["days"], out["total"] = list(days.values()), total
    return out
