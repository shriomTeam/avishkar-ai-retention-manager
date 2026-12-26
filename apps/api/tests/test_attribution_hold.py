"""After the upgrade, results for earlier sends stay exactly as stored until the job is run with ATTRIBUTION_APPLY=1."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import orchestration
from app.modules import actions, patients, reports

NOW = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)
CUTOVER = NOW - timedelta(days=10)


@pytest.fixture
def job(db, monkeypatch):
    @contextmanager
    def session():  # on the test's connection, so the job's commit and rollback stay inside the test
        with Session(bind=db.connection(), join_transaction_mode="create_savepoint") as s:
            yield s

    monkeypatch.setattr(orchestration, "SessionLocal", session)


def _sent(db, p, when):
    a = actions.create_action(db, p, "reactivation", source="manual", channel="sms", cooldown_days=0)
    a.status, a.sent_at = "done", when
    db.flush()
    return a


def _appt(db, tenant, p, ext, booked_at, status="booked", price=None):
    return patients.upsert_appointment(db, tenant.id, "test", ext, patient_id=p.id, service_name="Facial",
                                       start_at=NOW + timedelta(days=20), booked_at=booked_at, status=status, price=price)


def _stored(db, tenant):
    rows = db.execute(text("SELECT * FROM retention.outcomes WHERE tenant_id = :t ORDER BY appointment_id"),
                      {"t": tenant.id}).mappings()
    return {r["appointment_id"]: dict(r) for r in rows}


def _upgraded_clinic(db, tenant, make_patient):
    """One result stored before the upgrade, then the hold the migration puts on existing clinics."""
    old = make_patient()
    _sent(db, old, CUTOVER - timedelta(days=5))
    appt = _appt(db, tenant, old, "old", CUTOVER - timedelta(days=4))
    reports.attribute_outcomes(db, tenant.id)
    tenant.settings = {"attribution_hold_before": CUTOVER.isoformat()}
    db.commit()
    return old, appt


def test_stored_results_do_not_change_automatically(db, tenant, make_patient):
    old, appt = _upgraded_clinic(db, tenant, make_patient)
    before = _stored(db, tenant)
    assert len(before) == 1

    # Each of these would change the stored result under a full recalculation.
    appt.status, appt.price = "closed", Decimal("120")
    _appt(db, tenant, old, "old-second", CUTOVER - timedelta(days=3))  # a second booking from the same old send
    tenant.settings = {**tenant.settings, "attribution_days": 1}
    db.flush()
    assert reports.attribute_outcomes(db, tenant.id) == 0
    assert _stored(db, tenant) == before

    appt.status = "cancelled"
    db.flush()
    reports.attribute_outcomes(db, tenant.id)
    assert _stored(db, tenant) == before  # still stored
    assert reports.summary(db, tenant.id, 30, NOW)["metrics"]["bookings"] == 0  # but no longer counted


def test_new_sends_follow_the_new_rule_during_the_hold(db, tenant, make_patient):
    _upgraded_clinic(db, tenant, make_patient)
    held = _stored(db, tenant)
    p = make_patient()
    _sent(db, p, CUTOVER + timedelta(days=1))
    appt = _appt(db, tenant, p, "new", NOW + timedelta(days=12))  # 21 days later: inside 30, outside the old 14

    assert reports.attribute_outcomes(db, tenant.id) == 1
    assert appt.id in _stored(db, tenant)
    appt.status = "cancelled"
    db.flush()
    reports.attribute_outcomes(db, tenant.id)
    assert _stored(db, tenant) == held  # new results are recalculated, the held one is left alone


def test_only_the_job_with_apply_releases_the_hold(db, tenant, make_patient, job):
    old, appt = _upgraded_clinic(db, tenant, make_patient)
    appt.status = "no_show"
    db.commit()
    before = _stored(db, tenant)

    [preview] = orchestration.run_attribution_job(tenant_id=tenant.id)
    assert (preview["before"]["bookings"], preview["after"]["bookings"]) == (1, 0)
    reports.attribute_outcomes(db, tenant.id)
    assert _stored(db, tenant) == before

    orchestration.run_attribution_job(apply=True, tenant_id=tenant.id)
    assert _stored(db, tenant) == {}
    db.refresh(tenant)
    assert "attribution_hold_before" not in tenant.settings
    appt.status = "booked"  # released: automatic runs now recalculate everything
    db.commit()
    assert reports.attribute_outcomes(db, tenant.id) == 1
