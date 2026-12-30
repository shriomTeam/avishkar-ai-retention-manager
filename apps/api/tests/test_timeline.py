"""The patient timeline: what goes on it, once, and the two things staff correct. Synthetic data only."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import orchestration
from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.main import create_app
from app.modules import actions, audit, outreach, patients
from app.modules.actions import service as actions_service
from app.modules.audit import AuditEvent
from app.modules.audit import service as audit_service
from app.modules.outreach import Message
from app.modules.outreach import service as out_service

CLIENTS = ("Client ID,First Name,Last Name,Email,Phone,SMS consent\n"
           "1,Zelda,Quartz,zelda@example.com,+16025550100,yes\n")
VISITS = ("Appointment ID,Client ID,Date,Service,Status,Price,Booked On,Booking Channel\n"
          "A1,1,2026-01-10 10:00,Facial,completed,120.555,2026-01-02,Téléphone\n"
          "A2,1,2027-02-01 10:00,Facial,booked,,2026-01-05,\n"
          "A3,1,2025-11-01 10:00,Facial,cancelled,,,\n")


@pytest.fixture
def client(db, tenant):
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: Principal(owner.id, tenant.id, "owner", owner.email)
    return TestClient(app)


@pytest.fixture
def sms(monkeypatch):
    monkeypatch.setattr(out_service, "get_sms_provider",
                        lambda: SimpleNamespace(name="spy", send=lambda to, body, frm: f"pid-{to}-{len(body)}"))
    monkeypatch.setattr(out_service, "enqueue", lambda *a, **k: None)


def _up(db, tenant, text):
    return orchestration.import_client_file(db, tenant, "csv", "auto", text.encode(), filename="f.csv",
                                            consent=False, user_email="owner@example.com")


def _patient(db, tenant):
    p = patients.find_patient_by_external(db, tenant.id, "csv", "1")
    db.refresh(p)
    return p


def _types(db, tenant, p):
    db.flush()
    return [e.event_type for e in db.scalars(select(AuditEvent).where(
        AuditEvent.tenant_id == tenant.id, AuditEvent.patient_id == p.id).order_by(AuditEvent.id))]


def _timeline(client, p):
    r = client.get(f"/api/patients/{p.id}/timeline")
    assert r.status_code == 200, r.text
    return r.json()


def test_uploading_the_same_files_again_adds_nothing(db, tenant):
    _up(db, tenant, CLIENTS)
    _up(db, tenant, VISITS)
    p = _patient(db, tenant)
    first = _types(db, tenant, p)
    assert sorted(first) == sorted(["record_added", "booked", "visit", "booked", "booking_cancelled"])
    for text in (CLIENTS, VISITS, CLIENTS, VISITS):
        _up(db, tenant, text)
    assert _types(db, tenant, p) == first


def test_a_row_repeated_inside_one_file_adds_nothing_when_uploaded_again(db, tenant):
    twice = VISITS + "A1,1,2026-01-10 10:00,Facial,completed,99,2026-01-02,\n"  # same visit, another price
    _up(db, tenant, CLIENTS)
    _up(db, tenant, twice)
    p = _patient(db, tenant)
    first = _types(db, tenant, p)
    _up(db, tenant, twice)
    assert _types(db, tenant, p) == first


def test_changes_record_field_names_and_never_values(db, tenant, client):
    _up(db, tenant, CLIENTS)
    _up(db, tenant, VISITS)
    _up(db, tenant, "Client ID,Email,Phone,SMS consent\n1,new-address@example.com,+16025550199,no\n")
    _up(db, tenant, "Appointment ID,Client ID,Date,Service,Status\nA2,1,2027-02-03 10:00,Facial,cancelled\n")
    p = _patient(db, tenant)

    events = _timeline(client, p)["events"]
    changed = next(e for e in events if e["type"] == "record_changed")
    assert sorted(changed["fields"]) == ["email", "phone"] and changed["consent_off"] == ["sms"]
    assert any(e["type"] == "booking_changed" and e["fields"] == ["start_at"] for e in events)
    assert sum(e["type"] == "booking_cancelled" for e in events) == 2

    stored = [f"{e.summary} {e.meta}" for e in db.scalars(select(AuditEvent).where(
        AuditEvent.patient_id == p.id, AuditEvent.event_type.in_(list(audit_service.HISTORY_ONLY))))]
    assert stored
    for private in ("Zelda", "Quartz", "new-address", "zelda@", "5550199", "Facial"):
        assert not any(private in s for s in stored), private


def test_the_audit_log_page_leaves_patient_data_events_out(db, tenant):
    _up(db, tenant, CLIENTS)
    _up(db, tenant, VISITS)
    types = {e.event_type for e in audit_service.query(db, tenant.id, days=365)}
    assert "csv_import" in types and not types & set(audit_service.HISTORY_ONLY)


def test_visit_and_booking_show_their_own_dates(db, tenant, client):
    _up(db, tenant, CLIENTS)
    _up(db, tenant, VISITS)
    _up(db, tenant, "Appointment ID,Client ID,Date,Service,Status\nA4,1,2027-03-01 10:00,Peel,booked\n")
    events = _timeline(client, _patient(db, tenant))["events"]
    visit = next(e for e in events if e["type"] == "visit")
    booked = {e["service"] + e["visit_at"][:10]: e["at"] for e in events if e["type"] == "booked"}
    assert visit["at"].startswith("2026-01-10")
    assert booked["Facial2026-01-10"].startswith("2026-01-02")
    assert booked["Peel2027-03-01"] is None  # no booking date: the visit date is not used in its place


def test_send_delivery_reply_and_opt_out(db, tenant, make_patient, sms, client, monkeypatch):
    p = make_patient()
    a = actions.create_action(db, p, "reactivation", source="manual", channel="sms")
    out = Message(tenant_id=tenant.id, patient_id=p.id, action_id=a.id, channel="sms", direction="out", body="See you?",
                  provider="spy", provider_message_id="OUT1", status="sent")
    db.add(out)
    audit.record(db, tenant.id, "message_sent", "x - SMS sent", status="sent", patient_id=p.id, action_id=a.id)
    db.flush()
    for _ in range(2):  # providers repeat receipts
        outreach.update_delivery(db, "OUT1", "delivered")
    outreach.record_inbound_sms(db, tenant.sms_from_number, p.phone, "No thank you", "IN1")
    reply = db.scalar(select(Message).where(Message.provider_message_id == "IN1"))
    outreach.process_inbound(db, reply.id)
    outreach.record_inbound_sms(db, tenant.sms_from_number, p.phone, "STOP", "IN2")
    outreach.record_inbound_sms(db, tenant.sms_from_number, p.phone, "STOP", "IN3")

    events = _timeline(client, p)["events"]
    kinds = [e["type"] for e in events]
    assert kinds.count("sent") == 1 and kinds.count("delivered") == 1 and kinds.count("reply") == 3
    assert kinds.count("opt_out") == 1  # a second STOP changes nothing
    sent = next(e for e in events if e["type"] == "sent")
    assert (sent["text"], sent["outreach"], sent["channel"]) == ("See you?", "reactivation", "sms")
    assert sent["demo"] is False
    audit.record(db, tenant.id, "message_sent", "x - SMS sent to the demo contact (demo mode)", patient_id=p.id)
    assert sum(e["demo"] for e in _timeline(client, p)["events"]) == 1
    first = next(e for e in events if e["type"] == "reply" and e["text"] == "No thank you")
    assert first["sentiment"] in ("positive", "neutral", "negative")

    url = f"/api/patients/{p.id}/replies/{first['message_id']}/sentiment"
    assert client.put(url, json={"sentiment": "great"}).status_code == 422
    for _ in range(2):
        assert client.put(url, json={"sentiment": "negative"}).status_code == 200
    db.refresh(reply)
    assert reply.sentiment == "negative"
    assert _types(db, tenant, p).count("sentiment_corrected") == (0 if first["sentiment"] == "negative" else 1)
    assert client.put(f"/api/patients/{p.id}/replies/{out.id}/sentiment", json={"sentiment": "positive"}).status_code == 404


def test_call_outcome_is_on_the_timeline(db, tenant, make_patient, client):
    p = make_patient()
    a = actions.create_action(db, p, "reactivation", source="manual", channel="call")
    a.status = "awaiting_approval"
    db.flush()
    actions_service.mark_called(db, tenant.id, a.id, "owner@example.com", "left_voicemail")
    [call] = [e for e in _timeline(client, p)["events"] if e["type"] == "call_done"]
    assert call["outcome"] == "left_voicemail"


def test_booking_channel_comes_from_the_file_or_from_staff(db, tenant, client):
    _up(db, tenant, CLIENTS)
    _up(db, tenant, VISITS)
    p = _patient(db, tenant)

    def channels():
        return {a["start_at"][:10]: (a["id"], a["booking_channel"]) for a in _timeline(client, p)["appointments"]}

    assert channels()["2026-01-10"][1] == "telephone" and channels()["2027-02-01"][1] is None
    for day, channel in (("2027-02-01", "planity"), ("2026-01-10", "whatsapp")):
        url = f"/api/patients/{p.id}/appointments/{channels()[day][0]}/booking-channel"
        assert client.put(url, json={"channel": channel}).status_code == 200
        assert client.put(url, json={"channel": "carrier pigeon"}).status_code == 422
    before = _types(db, tenant, p)
    _up(db, tenant, VISITS)  # says telephone for A1: the staff pick stays
    assert (channels()["2027-02-01"][1], channels()["2026-01-10"][1]) == ("planity", "whatsapp")
    assert _types(db, tenant, p) == before


def test_another_clinic_cannot_read_or_change_a_timeline(db, tenant, make_patient, client):
    from app.modules.tenancy import create_tenant_with_owner

    other = create_tenant_with_owner(db, "Other", "X", "other-clinic@example.com", "O")
    p = patients.upsert_patient(db, other.id, "test", "1", first_name="Not", last_name="Yours")
    appt = patients.upsert_appointment(db, other.id, "test", "A", patient_id=p.id, status="booked",
                                       start_at=datetime.now(timezone.utc) + timedelta(days=1))
    assert client.get(f"/api/patients/{p.id}/timeline").status_code == 404
    url = f"/api/patients/{p.id}/appointments/{appt.id}/booking-channel"
    assert client.put(url, json={"channel": "planity"}).status_code == 404
