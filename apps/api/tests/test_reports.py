"""Booking attribution: a booking that follows our outreach is credited to it, once."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import orchestration
from app.modules import actions, audit, patients, reports
from app.modules.outreach import Message
from app.modules.reports import Outcome

NOW = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)


def _sent_action(db, p, when):
    a = actions.create_action(db, p, "reactivation", source="manual", channel="sms")
    a.status, a.sent_at = "sent", when
    db.add(Message(tenant_id=p.tenant_id, patient_id=p.id, action_id=a.id, channel="sms", direction="out", body="x",
                   provider="spy", status="delivered", created_at=when))
    db.flush()
    return a


def _appt(db, tenant, p, ext, booked_at, status="booked", price=None, start_at=NOW + timedelta(days=5), **extra):
    return patients.upsert_appointment(db, tenant.id, "test", ext, patient_id=p.id, service_name="Botox",
                                       provider_name="Dr. Patel", start_at=start_at,
                                       booked_at=booked_at, status=status, price=price, **extra)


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
    _appt(db, tenant, p, "late", NOW + timedelta(days=28))   # more than 30 days after the message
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


def _count(db, tenant):
    reports.attribute_outcomes(db, tenant.id)
    return len(db.scalars(select(Outcome).where(Outcome.tenant_id == tenant.id)).all())


def test_window_is_30_days_and_the_clinic_can_change_it(db, tenant, make_patient):
    p = make_patient()
    _sent_action(db, p, NOW - timedelta(days=29))
    _appt(db, tenant, p, "a1", NOW)
    assert _count(db, tenant) == 1
    tenant.settings = {"attribution_days": 14}
    db.flush()
    assert _count(db, tenant) == 0  # recalculated, not just left from before


def test_cancelled_and_no_show_bookings_stop_counting(db, tenant, make_patient):
    p = make_patient()
    _sent_action(db, p, NOW - timedelta(days=3))
    appt = _appt(db, tenant, p, "a1", NOW - timedelta(days=1), price=Decimal("100"))
    for gone in ("cancelled", "no_show"):
        appt.status = "booked"
        assert _count(db, tenant) == 1
        appt.status = gone
        assert _count(db, tenant) == 0
        assert reports.summary(db, tenant.id, 30, NOW)["metrics"]["bookings"] == 0


def test_nothing_counts_when_an_appointment_was_already_on_file(db, tenant, make_patient):
    p = make_patient()
    _sent_action(db, p, NOW - timedelta(days=3))
    held = _appt(db, tenant, p, "held", NOW - timedelta(days=20))
    _appt(db, tenant, p, "new", NOW - timedelta(days=1))
    assert _count(db, tenant) == 0
    held.status = "cancelled"  # a cancelled one does not block the rebooking
    assert _count(db, tenant) == 1


def test_date_only_booking_on_the_day_of_the_send_counts(db, tenant, make_patient):
    p = make_patient()
    _sent_action(db, p, NOW - timedelta(days=2))  # 10:00 in Phoenix on 26 Nov
    midnight = datetime(2026, 11, 26, 7, 0, tzinfo=timezone.utc)
    appt = _appt(db, tenant, p, "a1", midnight)
    assert _count(db, tenant) == 1
    appt.booked_at = midnight - timedelta(days=1)  # the day before
    assert _count(db, tenant) == 0
    appt.booked_at = midnight + timedelta(hours=8)  # that morning, with a real time, before the send
    assert _count(db, tenant) == 0


def test_a_visit_that_happened_before_the_message_is_not_credited(db, tenant, make_patient):
    p = make_patient()
    _sent_action(db, p, NOW - timedelta(days=3))
    _appt(db, tenant, p, "a1", NOW - timedelta(days=1), status="closed", start_at=NOW - timedelta(days=4))
    assert _count(db, tenant) == 0


def test_missing_booking_date_is_shown_apart_and_never_counted(db, tenant, make_patient):
    p = make_patient()
    _sent_action(db, p, NOW - timedelta(days=3))
    appt = _appt(db, tenant, p, "a1", None, first_seen_at=NOW - timedelta(days=1))
    assert _count(db, tenant) == 0
    m = reports.summary(db, tenant.id, 30, NOW)["metrics"]
    assert (m["bookings"], m["possible_bookings"]) == (0, 1)
    for seen in (NOW - timedelta(days=5), None):  # on file before the message, or from before we recorded this
        appt.first_seen_at = seen
        db.flush()
        assert reports.summary(db, tenant.id, 30, NOW)["metrics"]["possible_bookings"] == 0


def test_demo_mode_sends_do_not_count(db, tenant, make_patient):
    p = make_patient()
    a = _sent_action(db, p, NOW - timedelta(days=3))
    audit.record(db, tenant.id, "message_sent", "x - SMS sent to the demo contact (demo mode)", action_id=a.id)
    _appt(db, tenant, p, "a1", NOW - timedelta(days=1))
    assert _count(db, tenant) == 0


def test_a_csv_upload_attributes_bookings(db, tenant):
    def up(text):
        orchestration.import_client_file(db, tenant, "csv", "auto", text.encode(), filename="f.csv",
                                         user_email="owner@example.com")

    today = datetime.now(timezone.utc)
    up("Client ID,First Name\n9,Test\n")
    _sent_action(db, patients.find_patient_by_external(db, tenant.id, "csv", "9"), today - timedelta(days=3))
    head = "Client ID,Appointment ID,Date,Service,Booked On,Status\n"
    row = f"9,B1,{(today + timedelta(days=5)).date()},Facial,{(today - timedelta(days=1)).date()}"
    up(head + row + ",booked\n")
    assert len(db.scalars(select(Outcome).where(Outcome.tenant_id == tenant.id)).all()) == 1
    up(head + row + ",cancelled\n")
    assert db.scalars(select(Outcome).where(Outcome.tenant_id == tenant.id)).all() == []


def test_recalculation_job_previews_before_it_saves(db, tenant, make_patient, monkeypatch):
    from contextlib import contextmanager

    from sqlalchemy.orm import Session

    p = make_patient()
    _sent_action(db, p, NOW - timedelta(days=3))
    appt = _appt(db, tenant, p, "a1", NOW - timedelta(days=1))
    reports.attribute_outcomes(db, tenant.id)
    appt.status = "cancelled"
    db.commit()

    @contextmanager
    def session():  # its own session on the test's connection, so commit and rollback stay inside the test
        with Session(bind=db.connection(), join_transaction_mode="create_savepoint") as s:
            yield s

    monkeypatch.setattr(orchestration, "SessionLocal", session)
    [row] = orchestration.run_attribution_job(tenant_id=tenant.id)
    assert (row["before"]["bookings"], row["after"]["bookings"], row["saved"]) == (1, 0, False)
    assert reports.totals(db, tenant.id)["bookings"] == 1
    orchestration.run_attribution_job(apply=True, tenant_id=tenant.id)
    assert reports.totals(db, tenant.id)["bookings"] == 0


def test_attribution_job_saves_only_with_apply(db, tenant, make_patient, monkeypatch):
    @contextmanager
    def session():  # on the test's connection, so the job's commit and rollback stay inside the test
        with Session(bind=db.connection(), join_transaction_mode="create_savepoint") as s:
            yield s

    monkeypatch.setattr(orchestration, "SessionLocal", session)
    p = make_patient()
    _sent_action(db, p, NOW - timedelta(days=3))
    _appt(db, tenant, p, "a1", NOW - timedelta(days=1))
    db.commit()

    [preview] = orchestration.run_attribution_job(tenant_id=tenant.id)
    assert (preview["before"]["bookings"], preview["after"]["bookings"]) == (0, 1)
    assert reports.totals(db, tenant.id)["bookings"] == 0
    orchestration.run_attribution_job(apply=True, tenant_id=tenant.id)
    assert reports.totals(db, tenant.id)["bookings"] == 1
