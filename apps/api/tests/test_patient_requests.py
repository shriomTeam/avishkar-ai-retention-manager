"""A patient's own requests (a copy of their data, or its deletion), and no names in the activity log."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_db
from app.main import create_app
from app.modules import actions, audit, nurture, outreach, patients, sync, tenancy

NOW = datetime.now(timezone.utc)


@pytest.fixture
def day(monkeypatch):
    from app.modules.outreach import service

    monkeypatch.setattr(service, "_quiet_until", lambda tenant, now: None)


@pytest.fixture
def client(db, tenant, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db

    def _as(role="owner"):
        email = next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner").email
        if role != "owner":
            email = f"{role}@example.com"
            tenancy.add_user(db, tenant.id, email, "", "staff")
        c = TestClient(app)
        assert c.post("/api/auth/dev-login", json={"email": email}).status_code == 200
        return c

    return _as


@pytest.fixture
def jane(db, tenant, make_patient, day):
    """A patient with a visit, a purchase, a text in each direction and an open card."""
    p = make_patient(first_name="Jane", last_name="Roe", phone="+15125550142", email="jane@example.com")
    p.external_id = "G-100"
    patients.upsert_appointment(db, tenant.id, p.source, "A-1", patient_id=p.id, service_name="Facial",
                                start_at=NOW - timedelta(days=200), status="closed", price=Decimal("120"))
    patients.upsert_sale(db, tenant.id, p.source, "S-1", patient_id=p.id, sold_at=NOW - timedelta(days=200),
                         total=Decimal("120"))
    patients.recompute_stats(db, tenant.id)
    outreach.send_staff_text(db, tenant.id, p.id, "Hello Jane, see you soon", "desk@example.com")
    actions.create_action(db, p, "reactivation", context="Jane Roe has not visited")
    db.flush()
    return p


def _log(c):
    return [e["summary"] for e in c.get("/api/audit?days=1").json()]


def test_log_lines_hold_no_name_but_read_with_it(db, tenant, client, jane):
    stored = [e.summary for e in audit.for_patient(db, tenant.id, jane.id)]
    assert stored and all("Jane" not in s and "Roe" not in s for s in stored)
    owner = client()
    assert any(s.startswith("Jane Roe - ") for s in _log(owner))
    assert "Jane Roe - " in owner.get("/api/audit/export.csv?days=1").text
    assert owner.get("/api/audit/export.pdf?days=1").content.startswith(b"%PDF")


def test_provider_errors_in_the_log_lose_numbers_and_addresses(db, tenant):
    e = audit.record(db, tenant.id, "blocked", "x", meta={"error": "The 'To' number +1 512 555 0142 or jane@example.com"})
    assert e.meta["error"] == "The 'To' number [number] or [email]"


def test_download_has_everything_and_only_that_patient(db, tenant, client, jane, make_patient):
    make_patient(first_name="Other", last_name="Person")
    r = client().get(f"/api/privacy/patients/{jane.id}/data")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    d = r.json()
    assert d["profile"]["email"] == "jane@example.com"
    assert d["appointments"][0]["service_name"] == "Facial" and d["purchases"] and d["cards"]
    assert d["messages"][0]["text"].startswith("Hello Jane")
    assert d["permission_history"] is not None and d["activity_log"]
    assert "Other" not in r.text
    assert any("data downloaded" in s for s in _log(client()))


def test_search_finds_any_patient_and_treats_percent_as_text(client, jane):
    owner = client()
    for q in ("jane ro", "JANE@EXAMPLE", "5550142"):
        assert [x["id"] for x in owner.get("/api/privacy/patients", params={"q": q}).json()] == [str(jane.id)]
    assert owner.get("/api/privacy/patients", params={"q": "%%"}).json() == []
    assert owner.get("/api/privacy/patients", params={"q": "a"}).status_code == 422


def test_only_an_owner_can_search_download_or_delete(client, jane):
    desk = client("desk")
    assert desk.get("/api/privacy/patients?q=jane").status_code == 403
    assert desk.get(f"/api/privacy/patients/{jane.id}/data").status_code == 403
    assert desk.post(f"/api/privacy/patients/{jane.id}/erase", json={"confirm_name": "Jane Roe"}).status_code == 403
    assert jane.first_name == "Jane"


def test_another_clinic_cannot_see_the_patient(db, client, jane):
    other = tenancy.create_tenant_with_owner(db, "Other", "Austin", "boss@other.test", "Boss")
    jane.tenant_id = other.id
    db.flush()
    owner = client()
    assert owner.get(f"/api/privacy/patients/{jane.id}/data").status_code == 404
    assert owner.post(f"/api/privacy/patients/{jane.id}/erase", json={"confirm_name": "Jane Roe"}).status_code == 404
    assert owner.get("/api/privacy/patients?q=jane").json() == []


def test_delete_needs_the_name(client, jane):
    r = client().post(f"/api/privacy/patients/{jane.id}/erase", json={"confirm_name": "Jane"})
    assert r.status_code == 422 and jane.first_name == "Jane"


def _erase(c, p, name="  jane   roe "):
    r = c.post(f"/api/privacy/patients/{p.id}/erase", json={"confirm_name": name})
    assert r.status_code == 200, r.text
    return r.json()


def test_delete_removes_the_person_and_keeps_the_totals(db, tenant, client, jane):
    before = patients.segment_counts(db, tenant.id)["total"]
    owner = client()
    assert _erase(owner, jane)["same_contact"] == []
    db.refresh(jane)
    assert (jane.first_name, jane.email, jane.phone, jane.gender) == ("Deleted", None, None, None)
    assert not jane.sms_opt_in and not jane.email_opt_in and jane.erased_at
    assert jane.visit_count == 1 and jane.ltv == Decimal("120")
    assert db.scalars(select(patients.Sale).where(patients.Sale.patient_id == jane.id)).one().total == Decimal("120")
    assert patients.segment_counts(db, tenant.id)["total"] == before - 1

    for m in db.scalars(select(outreach.Message).where(outreach.Message.patient_id == jane.id)):
        db.refresh(m)
        assert m.body == "" and m.subject is None
    for a in db.scalars(select(actions.Action).where(actions.Action.patient_id == jane.id)):
        db.refresh(a)
        assert not (a.draft_body or a.context or a.reason or a.action_text or a.meta or a.drafts)
        assert a.status in ("blocked", "done")

    assert any(s.startswith("Deleted patient - ") for s in _log(owner))
    assert "Jane Roe" not in owner.get("/api/audit/export.csv?days=1").text
    assert all(x["patient_id"] != str(jane.id) for x in owner.get("/api/conversations").json())
    assert owner.get(f"/api/conversations/{jane.id}").status_code == 404
    assert owner.get("/api/privacy/patients?q=Deleted").json() == []
    assert owner.get(f"/api/privacy/patients/{jane.id}/data").status_code == 404
    assert owner.post(f"/api/privacy/patients/{jane.id}/erase", json={"confirm_name": "Deleted patient"}).status_code == 404
    assert actions.create_action(db, jane, "recall") is None


def test_a_later_sync_adds_nothing_back(db, tenant, client, jane):
    _erase(client(), jane)
    norm = sync.Normalizer(db, tenant.id, jane.source)
    guest = sync.normalizer.GuestDTO(external_id="G-100", first_name="Jane", last_name="Roe", email="jane@example.com",
                                     phone="+15125550142", sms_opt_in=True, email_opt_in=True, gender="f")
    norm.apply_one(sync.normalizer.CanonicalEvent.upsert(guest))
    norm.apply_one(sync.normalizer.CanonicalEvent.upsert(sync.normalizer.AppointmentDTO(
        external_id="A-2", guest_external_id="G-100", guest=guest, service_name="Laser", provider_name=None,
        start_at=NOW + timedelta(days=3), booked_at=NOW, status="booked", price=Decimal("50"),
        invoice_external_id=None, service_category=None)))
    patients.recompute_stats(db, tenant.id)
    db.refresh(jane)
    assert (jane.first_name, jane.email, jane.phone, jane.gender) == ("Deleted", None, None, None)
    assert jane.segment == "erased" and jane.next_appt_at is None
    assert not db.scalars(select(patients.Appointment).where(patients.Appointment.external_id == "A-2")).first()
    assert patients.grant_consent(db, tenant.id, {jane.id}, ["sms_opt_in", "email_opt_in"]) == 0


def test_the_same_person_under_a_new_id_gets_no_messages(db, tenant, client, jane):
    _erase(client(), jane)
    again = patients.upsert_patient(db, tenant.id, "csv", "NEW-1", first_name="Jane", phone="+15125550142",
                                    email="JANE@example.com", sms_opt_in=True, email_opt_in=True)
    assert not again.sms_opt_in and not again.email_opt_in


def test_a_shared_phone_does_not_silence_the_other_person(db, tenant, client, jane, make_patient):
    child = make_patient(first_name="Kid", phone=jane.phone, email="kid@example.com")
    out = _erase(client(), jane)
    assert [x["id"] for x in out["same_contact"]] == [str(child.id)]
    db.refresh(child)
    assert child.sms_opt_in and child.sms_opted_out_at is None and child.first_name == "Kid"
    again = patients.upsert_patient(db, tenant.id, "csv", "NEW-2", email="jane@example.com", email_opt_in=True)
    assert not again.email_opt_in  # her own address is still blocked


def test_stored_webhooks_are_emptied(db, tenant, client, jane):
    def event(key, status, payload):
        row = sync.IngestEvent(tenant_id=tenant.id, provider="zenoti", pipe="webhook", dedupe_key=key,
                               status=status, payload=payload)
        db.add(row)
        return row

    done = event("1", "processed", {"email": "jane@example.com"})
    hers = event("2", "failed", {"guest": {"id": "G-100"}})
    someone = event("3", "failed", {"guest": {"id": "G-999"}})
    db.flush()
    _erase(client(), jane)
    for row in (done, hers, someone):
        db.refresh(row)
    assert done.payload == {} and hers.payload == {} and hers.status == "ignored"
    assert someone.payload == {"guest": {"id": "G-999"}} and someone.status == "failed"


def test_an_approved_message_is_not_sent_after_deletion(db, tenant, client, jane):
    a = actions.create_action(db, jane, "reply", source="reply", channel="sms")
    actions.apply_draft(db, a, action_text="SMS reply", body="See you Friday", subject=None, call_script=None,
                        sentiment="neutral", channel="sms", model="t", fallback=False)
    actions.approve(db, tenant.id, a.id, "desk@example.com")
    sent_before = len(db.scalars(select(outreach.Message).where(outreach.Message.patient_id == jane.id)).all())
    _erase(client(), jane)
    outreach.send_action(db, a.id)
    assert len(db.scalars(select(outreach.Message).where(outreach.Message.patient_id == jane.id)).all()) == sent_before


def test_nurture_forgets_the_patient(db, tenant, client, jane):
    nurture.sync_from_visits(db, tenant)
    _erase(client(), jane)
    nurture.refresh_journeys(db, tenant)
    assert not db.scalars(select(nurture.NurtureJourney).where(nurture.NurtureJourney.patient_id == jane.id)).all()


def test_delete_removes_message_text_shared_with_avishkar(db, tenant, client, jane):
    a = actions.create_action(db, jane, "recall", channel="sms")
    db.add(actions.MessageFeedback(tenant_id=tenant.id, action_id=a.id, template_id=uuid.uuid4(), decision="edited",
                                   reason="tone", subject="How is your back", body="{first_name}, how is your back?"))
    db.flush()
    _erase(client(), jane)
    row = db.scalars(select(actions.MessageFeedback).where(actions.MessageFeedback.action_id == a.id)).one()
    db.refresh(row)
    assert (row.body, row.subject) == (None, None)
    assert (row.decision, row.reason) == ("edited", "tone")  # the counts for the template stay
