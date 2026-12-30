"""The monthly report: who counts, in which month, and two revenue figures that are never mixed. Synthetic data only."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.main import create_app
from app.modules import actions, audit, erasure, patients, reports
from app.modules.outreach import Message
from app.modules.reports import monthly

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _at(month, day, hour=10, minute=0):
    return datetime(2026, month, day, hour, minute, tzinfo=PARIS)


@pytest.fixture
def paris(db, tenant):
    tenant.timezone = "Europe/Paris"
    tenant.settings = {"currency": "EUR"}
    db.flush()
    return tenant


def _send(db, p, when, status="delivered", demo=False):
    a = actions.create_action(db, p, "reactivation", source="manual", channel="sms", cooldown_days=0)
    a.status, a.sent_at = "done", when
    db.add(Message(tenant_id=p.tenant_id, patient_id=p.id, action_id=a.id, channel="sms", direction="out", body="x",
                   provider="spy", status=status))
    if demo:
        audit.record(db, p.tenant_id, "message_sent", "SMS sent to the demo contact (demo mode)", action_id=a.id)
    db.flush()
    return a


def _call(db, p, when, outcome):
    a = actions.create_action(db, p, "reactivation", source="manual", channel="call", cooldown_days=0)
    a.status, a.sent_at, a.call_outcome = "done", when, outcome
    db.flush()
    return a


def _reply(db, p, when, sentiment):
    db.add(Message(tenant_id=p.tenant_id, patient_id=p.id, channel="sms", direction="in", body="y", provider="spy",
                   status="processed", sentiment=sentiment, created_at=when))
    db.flush()


def _book(db, p, booked, start, status="closed", price=None, service="Facial", channel=None):
    return patients.upsert_appointment(db, p.tenant_id, "test", uuid.uuid4().hex, patient_id=p.id, service_name=service,
                                       start_at=start, booked_at=booked, status=status,
                                       price=None if price is None else Decimal(price), booking_channel=channel)


def _sale(db, p, when, total):
    patients.upsert_sale(db, p.tenant_id, "test", uuid.uuid4().hex, patient_id=p.id, sold_at=when,
                         total=Decimal(total), status="closed", number=None, lines=[])


def _report(db, tenant, month, now=NOW):
    reports.attribute_outcomes(db, tenant.id)
    return monthly.monthly(db, tenant.id, month, now)


def test_contacted_means_delivered_or_sent_or_reached_by_phone(db, paris, make_patient):
    ok = [make_patient() for _ in range(3)]
    _send(db, ok[0], _at(10, 5))
    _send(db, ok[1], _at(10, 5), status="sent")
    _call(db, ok[2], _at(10, 5), "reached")
    _send(db, ok[0], _at(10, 9))  # a second message: still one patient
    _send(db, make_patient(), _at(10, 5), status="failed")
    _send(db, make_patient(), _at(10, 5), demo=True)
    _call(db, make_patient(), _at(10, 5), "left_voicemail")
    assert _report(db, paris, "2026-10")["contacted"] == 3


def test_the_month_is_the_outreach_month_on_the_clinic_clock(db, paris, make_patient):
    p = make_patient()
    _send(db, p, _at(11, 1, 0, 30))  # still 31 October in UTC
    _book(db, p, _at(11, 30), _at(12, 5), price="80")  # booked late in the window, visited the month after
    assert _report(db, paris, "2026-10")["contacted"] == 0
    november = _report(db, paris, "2026-11")
    assert (november["contacted"], november["booked"], november["returned"]) == (1, 1, 1)
    assert _report(db, paris, "2026-12")["booked"] == 0


def test_replies_bookings_prices_and_sales(db, paris, make_patient):
    patients.upsert_service(db, paris.id, "test", "s1", name="Peel", price=Decimal("90"), category=None,
                            duration_minutes=None, active=True)
    a, b, c, d = [make_patient() for _ in range(4)]
    for p in (a, b, c, d):
        _send(db, p, _at(10, 5))
    _reply(db, a, _at(10, 6), "positive")
    _reply(db, a, _at(10, 7), "neutral")
    _reply(db, b, _at(10, 6), "negative")
    _reply(db, c, _at(10, 1), "positive")  # before the message: not a reply to it
    _book(db, a, _at(10, 7), _at(10, 15), price="120", channel="telephone")
    _book(db, a, _at(10, 7), _at(10, 22), price="50", channel="planity")  # one patient, two bookings, two channels
    _book(db, b, _at(10, 7), _at(10, 16), service=" peel ", channel="whatsapp")  # price from the catalog
    _book(db, c, _at(10, 7), _at(10, 17), status="booked", service="Unlisted")  # no price anywhere
    _book(db, d, _at(10, 7), _at(10, 18), status="cancelled", price="999")
    _sale(db, a, _at(10, 15, 11), "150")
    _sale(db, b, _at(10, 20), "70")  # another day: not counted

    r = _report(db, paris, "2026-10")
    assert (r["contacted"], r["replied"], r["positive"], r["booked"], r["returned"]) == (4, 2, 1, 3, 2)
    assert (r["bookings"], r["estimated_revenue"], r["no_price"]) == (4, 260.0, 1)
    assert (r["visit_day_sales"], r["visits_with_sale"], r["currency"]) == (150.0, 1, "EUR")
    by = {c["channel"]: c for c in r["by_channel"]}
    assert (by["telephone"]["booked"], by["telephone"]["estimated_revenue"], by["telephone"]["visit_day_sales"]) == (1, 120.0, 150.0)
    assert (by["planity"]["estimated_revenue"], by["whatsapp"]["estimated_revenue"], by["unknown"]["no_price"]) == (50.0, 90.0, 1)


def test_no_sales_uploaded_is_not_zero(db, paris, make_patient):
    p = make_patient()
    _send(db, p, _at(10, 5))
    assert _report(db, paris, "2026-10")["visit_day_sales"] is None


def test_a_month_is_still_updating_until_the_window_closes(db, paris):
    closes = datetime(2026, 11, 1, tzinfo=PARIS) + timedelta(days=30)
    assert monthly.monthly(db, paris.id, "2026-10", closes - timedelta(minutes=1))["updating"] is True
    done = monthly.monthly(db, paris.id, "2026-10", closes)
    assert done["updating"] is False and done["final_on"] == "2026-12-01"


def test_anonymising_does_not_change_the_month(db, paris, make_patient):
    p = make_patient()
    _send(db, p, _at(10, 5))
    _reply(db, p, _at(10, 6), "positive")
    _book(db, p, _at(10, 7), _at(10, 15), price="120")
    before = _report(db, paris, "2026-10")
    erasure.anonymise(db, p, "owner@example.com")
    assert _report(db, paris, "2026-10") == before


def test_endpoint_and_currency_setting(db, paris):
    from app.modules.tenancy import list_users

    owner = list_users(db, paris.id)[0]
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: Principal(owner.id, paris.id, "owner", owner.email)
    client = TestClient(app)
    assert client.get("/api/reports/monthly?month=2026-10").json()["currency"] == "EUR"
    assert client.get("/api/reports/monthly?month=2026-13").status_code == 422
    settings = client.get("/api/settings").json()
    body = {k: settings[k] for k in ("name", "location", "timezone", "sms_from_number", "hipaa_baa_signed_on",
                                     "dormant_days", "today_digest_size", "max_messages_per_patient_per_7d",
                                     "booking_url", "review_url")}
    assert client.put("/api/settings", json={**body, "currency": "GBP"}).json()["currency"] == "GBP"
    assert client.put("/api/settings", json={**body, "currency": "BTC"}).status_code == 422
    assert client.get("/api/me").json()["tenant"]["currency"] == "GBP"
