"""Demo mode: every text and email goes to the clinic's demo contacts. A real patient is never contacted."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.security import Principal, current_principal, require_owner
from app.main import create_app
from app.modules import actions, outreach
from app.modules.outreach import service as out_service

NOON = datetime(2026, 11, 28, 19, 0, tzinfo=timezone.utc)  # 12:00 in Phoenix: not quiet hours
NIGHT = datetime(2026, 11, 29, 6, 0, tzinfo=timezone.utc)  # 23:00 in Phoenix


class Recorder:
    """Stands in for Twilio and SendGrid and remembers where each message went."""

    name = "mock"

    def __init__(self):
        self.sent = []

    def send(self, to, *args, **kw):
        self.sent.append((to, args))
        return f"id-{len(self.sent)}"


@pytest.fixture
def wire(monkeypatch):
    sms, email = Recorder(), Recorder()
    monkeypatch.setattr(out_service, "get_sms_provider", lambda: sms)
    monkeypatch.setattr(out_service, "get_email_provider", lambda: email)
    return sms, email


@pytest.fixture
def client(db, tenant):
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    principal = Principal(owner.id, tenant.id, "owner", owner.email)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: principal
    app.dependency_overrides[require_owner] = lambda: principal
    return TestClient(app)


def _approved(db, tenant, patient, channel):
    a = actions.create_action(db, patient, "reactivation", priority=80, channel=channel)
    actions.apply_draft(db, a, action_text="x", body=None, subject=None,
                        call_script=None, sentiment="neutral", channel=None, model="t", fallback=False)
    actions.approve(db, tenant.id, a.id, "owner@example.com", body="Hi, we miss you.",
                    subject="We miss you" if channel == "email" else None)
    return a


def _demo(tenant, phone="+14805550100", email="demo@example.com", on=True):
    tenant.settings = {**(tenant.settings or {}), "demo_mode": on, "demo_phone": phone, "demo_email": email}


def test_text_and_email_go_to_demo_contacts(db, tenant, make_patient, wire):
    sms, email = wire
    _demo(tenant)
    p = make_patient(first_name="Maya", last_name="Rao")
    assert out_service.send_action(db, _approved(db, tenant, p, "sms").id, NOON) == "sent"
    assert out_service.send_action(db, _approved(db, tenant, make_patient(), "email").id, NOON) == "sent"
    assert sms.sent[0][0] == "+14805550100" and sms.sent[0][1][0].startswith("[Demo · Maya Rao] Hi, we miss you.")
    assert email.sent[0][0] == "demo@example.com" and email.sent[0][1][0].startswith("[Demo · ")
    assert p.phone not in [to for to, _ in sms.sent]  # the patient got nothing


def test_missing_demo_contact_blocks_instead_of_sending_to_patient(db, tenant, make_patient, wire):
    sms, email = wire
    _demo(tenant, phone="", email="demo@example.com")
    a = _approved(db, tenant, make_patient(), "sms")
    assert out_service.send_action(db, a.id, NOON) == "blocked:demo_no_phone"
    assert sms.sent == [] and a.block_reason == "demo_no_phone"


def test_demo_mode_ignores_quiet_hours_but_normal_mode_does_not(db, tenant, make_patient, wire):
    _demo(tenant)
    assert out_service.send_action(db, _approved(db, tenant, make_patient(), "sms").id, NIGHT) == "sent"
    _demo(tenant, on=False)
    assert out_service.send_action(db, _approved(db, tenant, make_patient(), "sms").id, NIGHT) == "rescheduled"


def test_normal_mode_still_texts_the_patient(db, tenant, make_patient, wire):
    sms, _ = wire
    p = make_patient()
    out_service.send_action(db, _approved(db, tenant, p, "sms").id, NOON)
    assert sms.sent[0][0] == p.phone and not sms.sent[0][1][0].startswith("[Demo")


def test_reply_from_demo_phone_counts_as_last_patients_reply(db, tenant, make_patient, wire, monkeypatch):
    monkeypatch.setattr(out_service, "enqueue", lambda *a, **k: None)
    _demo(tenant)
    p = make_patient()
    out_service.send_action(db, _approved(db, tenant, p, "sms").id, NOON)
    r = outreach.record_inbound_sms(db, tenant.sms_from_number, "+14805550100", "Yes, Tuesday works", "SMdemo1")
    assert r == "queued"
    msg = db.scalars(__import__("sqlalchemy").select(outreach.Message).where(
        outreach.Message.provider_message_id == "SMdemo1")).one()
    assert msg.patient_id == p.id


def test_settings_api_turns_demo_mode_on_and_validates(client, db, tenant):
    base = client.get("/api/settings").json()
    body = {k: v for k, v in base.items() if k != "limits"}
    r = client.put("/api/settings", json={**body, "demo_mode": True, "demo_phone": "", "demo_email": ""})
    assert r.status_code == 422  # needs at least one demo contact
    r = client.put("/api/settings", json={**body, "demo_mode": True, "demo_phone": "4805550100", "demo_email": ""})
    assert r.status_code == 422  # phone must have a country code
    r = client.put("/api/settings", json={**body, "demo_mode": True, "demo_phone": "+14805550100",
                                          "demo_email": "Demo@Example.com"})
    assert r.status_code == 200, r.text
    assert r.json()["demo_mode"] is True and r.json()["demo_email"] == "Demo@example.com"
    me = client.get("/api/me").json()["tenant"]["demo"]
    assert me == {"enabled": True, "phone": "+14805550100", "email": "Demo@example.com"}


# ---------- test switch: quiet hours off ----------

def test_quiet_hours_switch_sends_at_night_only_while_on(db, tenant, make_patient, wire):
    sms, _ = wire
    assert out_service.send_action(db, _approved(db, tenant, make_patient(), "sms").id, NIGHT) == "rescheduled"  # default: held
    tenant.settings = {**(tenant.settings or {}), "quiet_hours_off": True}
    p = make_patient()
    assert out_service.send_action(db, _approved(db, tenant, p, "sms").id, NIGHT) == "sent"
    assert sms.sent[-1][0] == p.phone and not sms.sent[-1][1][0].startswith("[Demo")  # still the real patient
    tenant.settings = {**tenant.settings, "quiet_hours_off": False}
    assert out_service.send_action(db, _approved(db, tenant, make_patient(), "sms").id, NIGHT) == "rescheduled"  # held again


def test_quiet_hours_switch_does_not_skip_consent(db, tenant, make_patient, wire):
    tenant.settings = {**(tenant.settings or {}), "quiet_hours_off": True}
    p = make_patient()
    p.sms_opt_in = False
    a = _approved(db, tenant, p, "sms")
    assert out_service.send_action(db, a.id, NIGHT).startswith("blocked")


def test_settings_api_saves_quiet_hours_switch_and_reports_it(client, db, tenant):
    body = {k: v for k, v in client.get("/api/settings").json().items() if k != "limits"}
    assert body["quiet_hours_off"] is False
    r = client.put("/api/settings", json={**body, "quiet_hours_off": True})
    assert r.status_code == 200 and r.json()["quiet_hours_off"] is True
    assert client.get("/api/me").json()["tenant"]["quiet_hours_off"] is True
    # A save that does not mention the switch leaves it as it is.
    body2 = {k: v for k, v in body.items() if k != "quiet_hours_off"}
    assert client.put("/api/settings", json=body2).json()["quiet_hours_off"] is True
    assert client.put("/api/settings", json={**body, "quiet_hours_off": False}).json()["quiet_hours_off"] is False
