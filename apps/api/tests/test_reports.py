"""Booking attribution: a booking that follows our outreach is credited to it, once."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.modules import actions, patients, reports
from app.modules.reports import Outcome

NOW = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)


def _sent_action(db, p, when):
    a = actions.create_action(db, p, "reactivation", source="manual", channel="sms")
    a.status, a.sent_at = "sent", when
    db.flush()
    return a


def _appt(db, tenant, p, ext, booked_at, status="booked", price=None):
    return patients.upsert_appointment(db, tenant.id, "test", ext, patient_id=p.id, service_name="Botox",
                                       provider_name="Dr. Patel", start_at=NOW + timedelta(days=5),
                                       booked_at=booked_at, status=status, price=price)


def test_booking_after_outreach_is_attributed_and_revenue_filled_when_closed(db, tenant, make_patient):
    p = make_patient()
    a = _sent_action(db, p, NOW - timedelta(days=3))
    appt = _appt(db, tenant, p, "a1", NOW - timedelta(days=1))
    assert reports.attribute_outcomes(db, tenant.id) == 1
    assert reports.attribute_outcomes(db, tenant.id) == 0  # running again adds nothing
    o = db.scalar(select(Outcome).where(Outcome.appointment_id == appt.id))
    assert o.action_id == a.id and o.revenue == 0

    appt.status, appt.price = "closed", Decimal("450")
    reports.attribute_outcomes(db, tenant.id)
    db.refresh(o)
    assert o.revenue == Decimal("450")
    rev, n = reports.revenue_between(db, tenant.id, NOW - timedelta(days=7), NOW + timedelta(days=1))
    assert (rev, n) == (Decimal("450"), 1)


def test_booking_before_outreach_or_long_after_is_not_attributed(db, tenant, make_patient):
    p = make_patient()
    _sent_action(db, p, NOW - timedelta(days=3))
    _appt(db, tenant, p, "early", NOW - timedelta(days=10))  # booked before we messaged
    _appt(db, tenant, p, "late", NOW + timedelta(days=30))   # more than 14 days after
    assert reports.attribute_outcomes(db, tenant.id) == 0


def test_reply_rate_counts_patients_and_never_passes_100(db, tenant, make_patient):
    from app.modules.outreach import Message

    p = make_patient()
    when = NOW - timedelta(days=2)
    db.add(Message(tenant_id=tenant.id, patient_id=p.id, channel="sms", direction="out", body="hi", provider="spy", status="sent", created_at=when))
    for i in range(3):  # one patient writes three times: still one reply
        db.add(Message(tenant_id=tenant.id, patient_id=p.id, channel="sms", direction="in", body=f"yes {i}", provider="spy", status="received",
                       created_at=when + timedelta(hours=i + 1)))
    db.flush()
    m = reports.summary(db, tenant.id, 30, NOW)["metrics"]
    assert m["messages_sent"] == 1 and m["reply_rate"] == 100.0
