"""A made-up clinic with known figures, to check the patient page, anonymising and both reports by hand. LOCAL ONLY.

    docker compose run --rm -e APP_MODE=job -e JOB=sample-reports api python -m app.entrypoint

Creates "Sample Clinic (made-up data)" with owner@sample.test and staff@sample.test, and nothing else: other clinics
are not touched. Its main month is two months back, so that month's 30-day window has closed. Nothing is sent.
tests/test_sample_reports.py holds the figures it must give.
"""

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.modules import actions, audit, patients, reports, whatsapp
from app.modules.outreach import Message
from app.modules.tenancy import create_tenant_with_owner
from app.modules.tenancy.service import add_user, get_user_by_email

log = logging.getLogger(__name__)

OWNER, STAFF = "owner@sample.test", "staff@sample.test"
ZONE = "Europe/Paris"


def main_month(now: datetime) -> datetime:
    """The first day of the month two months before `now`, on the sample clinic's clock."""
    first = now.astimezone(ZoneInfo(ZONE)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    for _ in range(2):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


def build(db: Session, now: datetime, owner: str = OWNER, staff: str = STAFF):
    tenant = create_tenant_with_owner(db, "Sample Clinic (made-up data)", "Paris", owner, "Sample Owner")
    tenant.timezone = ZONE
    tenant.settings = {"currency": "EUR"}
    add_user(db, tenant.id, staff, "Sample Staff", "staff")
    month = main_month(now)
    day = lambda n, hour=10: month.replace(day=n, hour=hour)  # noqa: E731

    patients.upsert_service(db, tenant.id, "sample", "peel", name="Peel", category=None, duration_minutes=30,
                            price=Decimal("90"), active=True)
    whatsapp.set_rate(db, tenant.id, "FR", "marketing", "EUR", Decimal("0.10"))  # a made-up price, not a real tariff

    def person(n: int, first: str):
        return patients.upsert_patient(db, tenant.id, "sample", f"S{n}", first_name=first, last_name="Sample",
                                       email=f"{first.lower()}@sample.test", phone=f"+336399800{n:02d}",
                                       sms_opt_in=True, email_opt_in=True)

    def card(p, channel, when):
        a = actions.create_action(db, p, "reactivation", source="manual", channel=channel, cooldown_days=0)
        a.status, a.sent_at = "done", when
        db.flush()
        return a

    def send(p, when, channel="sms", status="delivered", category=None):
        a = card(p, "sms", when)
        a.channel = channel
        m = Message(tenant_id=tenant.id, patient_id=p.id, action_id=a.id, channel=channel, direction="out",
                    provider="mock", status=status, created_at=when, updated_at=when,
                    body=f"Hello {p.first_name}, we would love to see you again.", wa_category=category)
        db.add(m)
        db.flush()
        if status != "failed":
            audit.record(db, tenant.id, "message_sent", f"{channel.upper()} sent", status="sent",
                         patient_id=p.id, action_id=a.id).ts = when
            whatsapp.price_delivered(db, m, when)

    def call(p, when, outcome):
        a = card(p, "call", when)
        a.call_outcome = outcome
        audit.record(db, tenant.id, "call_done", "call completed", status="sent", patient_id=p.id, action_id=a.id,
                     meta={"outcome": outcome}).ts = when

    def reply(p, when, sentiment, body):
        m = Message(tenant_id=tenant.id, patient_id=p.id, channel="sms", direction="in", body=body, provider="mock",
                    status="processed", sentiment=sentiment, created_at=when)
        db.add(m)
        db.flush()
        audit.history(db, tenant.id, p.id, "reply", at=when, meta={"message_id": str(m.id)})

    def book(p, booked, start, *, status="closed", price=None, service="Facial", channel=None):
        a = patients.upsert_appointment(
            db, tenant.id, "sample", f"A-{p.external_id}", patient_id=p.id, service_name=service, start_at=start,
            booked_at=booked, status=status, price=None if price is None else Decimal(price), booking_channel=channel)
        audit.history(db, tenant.id, p.id, "booked", at=booked, meta={"appointment_id": str(a.id)})

    def sale(p, when, total, ref):
        patients.upsert_sale(db, tenant.id, "sample", ref, patient_id=p.id, sold_at=when, total=Decimal(total),
                             status="closed", number=ref, lines=[])

    alba, bruno, chloe, dario = person(1, "Alba"), person(2, "Bruno"), person(3, "Chloe"), person(4, "Dario")
    elise, farid, gina, hugo = person(5, "Elise"), person(6, "Farid"), person(7, "Gina"), person(8, "Hugo")
    ines, jules, kim = person(9, "Ines"), person(10, "Jules"), person(11, "Kim")

    send(alba, day(5))
    reply(alba, day(5, 15), "positive", "Yes, with pleasure!")
    book(alba, day(8), day(15), price="120", channel="telephone")
    sale(alba, day(15, 11), "150", "SALE-1")

    send(bruno, day(6), channel="whatsapp", category="marketing")
    reply(bruno, day(6, 18), "neutral", "Can I come next week?")
    book(bruno, day(9), day(16), service="Peel", channel="whatsapp")  # no price on the visit: the catalog's 90
    sale(bruno, day(20), "80", "SALE-2")  # not the visit day: not counted

    send(chloe, day(7))
    book(chloe, day(10), now + timedelta(days=20), status="booked", service="Consultation", channel="planity")

    send(dario, day(8))
    book(dario, day(9), day(18), status="cancelled", price="200")

    call(elise, day(9), "reached")
    send(farid, day(10), status="failed")
    call(gina, day(10), "left_voicemail")
    send(hugo, day(11))
    reply(hugo, day(11, 12), "negative", "Too expensive for me.")
    patients.upsert_appointment(  # no booking date: shown as a possible booking, never counted
        db, tenant.id, "sample", "A-S8", patient_id=hugo.id, service_name="Facial", start_at=day(22),
        booked_at=None, status="closed", price=Decimal("70"), booking_channel=None).first_seen_at = day(14)

    send(jules, day(6, 11), channel="whatsapp", category="marketing")
    send(ines, day(12), channel="whatsapp", category="utility")  # no utility rate: unpriced

    send(kim, now - timedelta(minutes=5))  # this month: still updating

    db.flush()
    patients.recompute_stats(db, tenant.id, now)
    reports.attribute_outcomes(db, tenant.id)
    return tenant


def run() -> int:
    if get_settings().env != "local":
        log.error("the sample data is made up and only runs with ENV=local")
        return 2
    with SessionLocal() as db:
        if get_user_by_email(db, OWNER):
            log.info("the sample clinic exists already: sign in as %s", OWNER)
            return 0
        now = datetime.now(timezone.utc)
        build(db, now)
        db.commit()
    log.info("sample clinic ready. Sign in as %s (or %s). Main month: %s", OWNER, STAFF, main_month(now).strftime("%Y-%m"))
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(run())
