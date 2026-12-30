"""The opt-out list by phone and email, and the permission history."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_db
from app.main import create_app
from app.modules import audit, erasure, outreach, patients, tenancy

NUMBER = "+16025550100"


def _text(db, tenant, from_number, body, sid):
    return outreach.record_inbound_sms(db, tenant.sms_from_number, from_number, body, sid)


def _blocked(db, tenant, patient, channel="sms"):
    return outreach.check_eligibility(db, tenant, patient, channel, datetime.now(timezone.utc))


def _history(db, tenant, patient):
    return [(e.channel, e.granted, e.source) for e in patients.consent_history(db, tenant.id, patient.id)]


def test_stop_covers_everyone_who_shares_the_number(db, tenant, make_patient):
    mother, daughter = make_patient(phone=NUMBER), make_patient(phone=NUMBER)
    assert _text(db, tenant, NUMBER, "STOP", "SM1") == "opted_out"
    for p in (mother, daughter):
        db.refresh(p)
        assert not p.sms_opt_in and p.sms_opted_out_at and _blocked(db, tenant, p) == "no_sms_consent"
        assert _history(db, tenant, p)[0] == ("sms", False, "reply")


def test_stop_covers_a_record_added_later(db, tenant, make_patient):
    make_patient(phone=NUMBER)
    _text(db, tenant, NUMBER, "STOP", "SM1")
    later = make_patient(phone=NUMBER, sms_opt_in=True)  # a new import says they agreed
    assert not later.sms_opt_in and later.sms_opted_out_at
    assert _history(db, tenant, later) == [("email", True, "test"), ("sms", False, "opt_out_list")]


def test_stop_from_a_number_nobody_has_yet(db, tenant, make_patient):
    assert _text(db, tenant, NUMBER, "STOP", "SM1") == "unknown_patient"
    assert not make_patient(phone=NUMBER, sms_opt_in=True).sms_opt_in


def test_start_from_a_number_nobody_has_lifts_the_list(db, tenant, make_patient):
    _text(db, tenant, NUMBER, "STOP", "SM1")
    _text(db, tenant, NUMBER, "START", "SM2")
    assert make_patient(phone=NUMBER, sms_opt_in=True).sms_opt_in


def test_the_send_check_reads_the_list_itself(db, tenant, make_patient):
    """Even if a patient's flags say yes, a listed number gets nothing."""
    make_patient(phone=NUMBER)
    _text(db, tenant, NUMBER, "STOP", "SM1")
    other = make_patient(phone="+16025550101")
    other.phone = NUMBER
    db.flush()
    assert other.sms_opt_in and _blocked(db, tenant, other) == "no_sms_consent"


def test_start_lifts_the_list_but_gives_nobody_else_permission(db, tenant, make_patient):
    a, b = make_patient(phone=NUMBER), make_patient(phone=NUMBER)
    _text(db, tenant, NUMBER, "STOP", "SM1")
    assert _text(db, tenant, NUMBER, "START", "SM2") == "opted_in"
    db.refresh(a)
    db.refresh(b)
    assert sorted([a.sms_opt_in, b.sms_opt_in]) == [False, True]
    assert a.sms_opted_out_at is None and b.sms_opted_out_at is None
    assert not patients.opted_out(db, tenant.id, "sms", NUMBER)


def test_stop_is_for_one_clinic(db, tenant, make_patient):
    make_patient(phone=NUMBER)
    _text(db, tenant, NUMBER, "STOP", "SM1")
    other = tenancy.create_tenant_with_owner(db, "Other", "", "other-owner@example.com", "O")
    assert patients.opted_out(db, tenant.id, "sms", NUMBER)
    assert not patients.opted_out(db, other.id, "sms", NUMBER)


def test_email_unsubscribe_covers_the_address_whatever_its_case(db, tenant, make_patient):
    a, b = make_patient(email="Sam@Example.com"), make_patient(email="sam@example.com")
    patients.mark_email_opted_out(db, a.id)
    db.refresh(b)
    assert not b.email_opt_in and _blocked(db, tenant, b, "email") == "no_email_consent"
    assert b.sms_opt_in  # the other channel is not touched


def test_staff_confirmation_cannot_override_a_stop(db, tenant, make_patient):
    _text(db, tenant, NUMBER, "STOP", "SM1")
    p = make_patient(phone=NUMBER, sms_opt_in=False, email_opt_in=False)
    patients.grant_consent(db, tenant.id, {p.id}, ["sms_opt_in", "email_opt_in"])
    db.refresh(p)
    assert not p.sms_opt_in and p.email_opt_in
    assert _history(db, tenant, p)[0] == ("email", True, "staff_confirmed")


def test_opt_out_twice_is_one_entry(db, tenant, make_patient):
    p = make_patient(phone=NUMBER)
    patients.mark_sms_opted_out(db, p.id)
    patients.mark_sms_opted_out(db, p.id)
    assert len(db.scalars(select(patients.OptOut).where(patients.OptOut.tenant_id == tenant.id)).all()) == 1
    assert [h for h in _history(db, tenant, p) if not h[1]] == [("sms", False, "reply")]


@pytest.fixture
def signed_in(db, tenant, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db

    def _as(role):
        owner = next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner")
        email = owner.email
        if role != "owner":
            email = f"{role}@example.com"
            tenancy.add_user(db, tenant.id, email, "", "staff")
        c = TestClient(app)
        assert c.post("/api/auth/dev-login", json={"email": email}).status_code == 200
        return c, email

    return _as


def test_front_desk_records_a_stop_by_phone_and_sees_the_history(db, signed_in, make_patient):
    desk, email = signed_in("desk")
    p = make_patient(phone=NUMBER)
    assert desk.post(f"/api/patients/{p.id}/opt-out", json={"channel": "sms"}).status_code == 200
    view = desk.get(f"/api/patients/{p.id}/consent").json()
    assert view["sms"]["allowed"] is False and view["sms"]["opted_out_at"] and view["email"]["allowed"] is True
    assert view["history"][0] | {"at": None} == {"at": None, "channel": "sms", "granted": False, "source": "staff", "by": email}
    # nothing lets staff undo it
    assert desk.delete(f"/api/patients/{p.id}/opt-out").status_code == 405


def test_another_clinic_cannot_read_or_change_a_patient(db, signed_in, make_patient):
    p = make_patient()
    other = tenancy.create_tenant_with_owner(db, "Other", "", "other-owner@example.com", "O")
    owner, _ = signed_in("owner")
    p.tenant_id = other.id
    db.flush()
    assert owner.get(f"/api/patients/{p.id}/consent").status_code == 404
    assert owner.post(f"/api/patients/{p.id}/opt-out", json={"channel": "sms"}).status_code == 404


def test_timeline_shows_stop_and_start_once_for_each_record_that_changed(db, tenant, make_patient):
    mother, daughter = make_patient(phone=NUMBER), make_patient(phone=NUMBER)
    _text(db, tenant, NUMBER, "STOP", "SM1")
    _text(db, tenant, NUMBER, "STOP", "SM2")  # a repeat is not a change
    for p in (mother, daughter):
        assert [e.event_type for e in audit.for_patient(db, tenant.id, p.id, ["opt_out", "opt_in"])] == ["opt_out"]
    patients.mark_sms_opted_in(db, mother.id)
    patients.mark_sms_opted_in(db, mother.id)
    assert sorted(e.event_type for e in audit.for_patient(db, tenant.id, mother.id, ["opt_out", "opt_in"])) == [
        "opt_in", "opt_out"]
    # The daughter lost the STOP but gave no permission, so nothing says she opted back in.
    assert [e.event_type for e in audit.for_patient(db, tenant.id, daughter.id, ["opt_out", "opt_in"])] == ["opt_out"]


def test_a_stop_still_holds_after_the_patient_is_anonymised(db, tenant, make_patient):
    p = make_patient(phone=NUMBER)
    _text(db, tenant, NUMBER, "STOP", "SM1")
    erasure.anonymise(db, p, "owner@example.com")
    later = make_patient(phone=NUMBER, first_name="Someone", last_name="Else", sms_opt_in=True)
    assert not later.sms_opt_in and later.sms_opted_out_at
