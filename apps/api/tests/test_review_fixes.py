"""Moved visits, bounced outreach, recalculating only the patients a webhook changed, and batch reads in imports."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import event, select

from app import orchestration
from app.modules import actions, patients, reports, sync
from app.modules.outreach import Message
from app.modules.patients import Appointment, Patient
from app.modules.reports import Outcome, monthly

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _file(db, tenant, rows):
    csv = "Client ID,First Name,Last Name,Appointment ID,Date,Service\n" + "".join(rows)
    return sync.ingest_csv(db, tenant.id, "zenoti", "appointment", csv.encode())


def _visit(db, tenant):
    return db.scalar(select(Appointment).where(Appointment.tenant_id == tenant.id))


def test_a_past_visit_moved_ahead_is_booked_again(db, tenant):
    soon = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%d")
    _file(db, tenant, ["C1,Ana,Lee,V1,2025-01-10,Facial\n"])
    assert _visit(db, tenant).status == "closed"
    _file(db, tenant, [f"C1,Ana,Lee,V1,{soon},Facial\n"])
    assert _visit(db, tenant).status == "booked"
    assert db.scalar(select(Patient).where(Patient.tenant_id == tenant.id)).next_appt_at is not None


def test_a_guess_still_does_not_undo_a_cancellation_that_did_not_move(db, tenant):
    _file(db, tenant, ["C1,Ana,Lee,V1,2025-01-10,Facial\n"])
    _visit(db, tenant).status = "cancelled"
    db.flush()
    _file(db, tenant, ["C1,Ana,Lee,V1,2025-01-10,Facial\n"])
    assert _visit(db, tenant).status == "cancelled"


def _outreach(db, p, when, status="delivered", outcome=None):
    a = actions.create_action(db, p, "reactivation", source="manual", channel="sms", cooldown_days=0)
    a.status, a.sent_at = "done", when
    if outcome:
        a.channel, a.call_outcome = "call", outcome
    else:
        db.add(Message(tenant_id=p.tenant_id, patient_id=p.id, action_id=a.id, channel="sms", direction="out", body="x",
                       provider="spy", status=status, created_at=when))
    db.flush()
    return a


def _book(db, p, ext, booked):
    return patients.upsert_appointment(db, p.tenant_id, "test", ext, patient_id=p.id, service_name="Facial",
                                       start_at=booked + timedelta(days=3), booked_at=booked, status="booked")


def _credited(db, tenant):
    return dict(db.execute(select(Outcome.patient_id, Outcome.action_id).where(Outcome.tenant_id == tenant.id)).all())


def test_outreach_that_reached_nobody_earns_no_booking(db, tenant, make_patient):
    when = NOW - timedelta(days=5)
    for n, how in enumerate(({"status": "failed"}, {"outcome": "left_voicemail"}, {"outcome": "no_answer"})):
        p = make_patient(phone=f"+1602555030{n}")
        _outreach(db, p, when, **how)
        _book(db, p, f"a{n}", NOW - timedelta(days=1))
    reports.attribute_outcomes(db, tenant.id)
    assert _credited(db, tenant) == {}


def test_a_later_bounce_leaves_the_booking_with_the_delivered_text(db, tenant, make_patient):
    p = make_patient()
    delivered = _outreach(db, p, datetime(2026, 11, 28, 10, tzinfo=timezone.utc))
    _outreach(db, p, datetime(2026, 12, 1, 10, tzinfo=timezone.utc), status="failed")
    _book(db, p, "a1", datetime(2026, 12, 3, 10, tzinfo=timezone.utc))
    reports.attribute_outcomes(db, tenant.id)
    assert _credited(db, tenant) == {p.id: delivered.id}
    assert monthly.monthly(db, tenant.id, "2026-11", NOW)["booked"] == 1
    assert monthly.monthly(db, tenant.id, "2026-12", NOW)["booked"] == 0


def test_recalculating_some_patients_leaves_the_others_alone(db, tenant, make_patient):
    a, b = make_patient(phone="+16025550401"), make_patient(phone="+16025550402")
    visits = {}
    for p in (a, b):
        _outreach(db, p, NOW - timedelta(days=5))
        visits[p.id] = _book(db, p, f"v-{p.id}", NOW - timedelta(days=1))
    assert reports.attribute_outcomes(db, tenant.id, set()) == 0 and _credited(db, tenant) == {}
    assert reports.attribute_outcomes(db, tenant.id, {a.id}) == 1
    assert set(_credited(db, tenant)) == {a.id}
    reports.attribute_outcomes(db, tenant.id)
    visits[a.id].status = visits[b.id].status = "cancelled"
    db.flush()
    reports.attribute_outcomes(db, tenant.id, {a.id})
    assert set(_credited(db, tenant)) == {b.id}


def test_an_import_reads_stored_rows_in_batches(db, tenant):
    """The number of queries must not grow with the number of rows that change nothing."""
    def selects(n):
        rows = [f"C{i},Ana{i},Lee,V{n}-{i},2025-01-10,Facial\n" for i in range(n)]
        _file(db, tenant, rows)
        seen = []
        listen = lambda conn, cur, statement, *a: seen.append(statement) if statement.startswith("SELECT") else None  # noqa: E731
        event.listen(db.get_bind(), "before_cursor_execute", listen)
        try:
            _file(db, tenant, rows)
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", listen)
        return len(seen)

    assert selects(60) <= selects(5) + 2


def test_a_client_file_twice_adds_no_history_and_keeps_the_figures(db, tenant):
    csv = ("Client ID,First Name,Last Name,Email,Date,Service,Status\n"
           "C1,Ana,Lee,ana@example.com,2025-01-10,Facial,completed\n").encode()
    from app.modules import audit

    def count():
        p = db.scalar(select(Patient).where(Patient.tenant_id == tenant.id))
        return len(audit.for_patient(db, tenant.id, p.id, ["record_added", "record_changed", "booked", "visit", "booking_changed"]))

    for _ in range(2):
        orchestration.import_client_file(db, tenant, "csv", "auto", csv, filename="f.csv", consent=False, user_email="o@x.example")
    first = count()
    orchestration.import_client_file(db, tenant, "csv", "auto", csv, filename="f.csv", consent=False, user_email="o@x.example")
    assert first and count() == first
