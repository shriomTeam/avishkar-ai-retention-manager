"""WhatsApp next to text and email. Meta approves the wording of every message we start, so nothing else may go out;
an answer within 24 hours after the patient wrote is free."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import Principal, current_admin, current_principal
from app.main import create_app
from app.modules import actions, outreach, templates, whatsapp_send
from app.modules.outreach import Message
from app.modules.templates import MessageTemplate
from app.modules.whatsapp_send import twilio as twilio_api

SENDER, PHONE = "+33644600001", "+32470123456"  # a Belgian patient: in France consent to texts does not cover WhatsApp
NOON = datetime(2026, 12, 21, 19, 0, tzinfo=timezone.utc)  # noon in Phoenix


@pytest.fixture
def client(db, tenant):
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: Principal(owner.id, tenant.id, "owner", owner.email)
    app.dependency_overrides[current_admin] = lambda: "admin@example.com"
    return TestClient(app)


@pytest.fixture
def connected(db, tenant):
    """A clinic with a WhatsApp sender, confirmed consent, and the starter messages approved by the admin and by Meta."""
    tenant.whatsapp_from_number = SENDER
    tenant.settings = {**(tenant.settings or {}), "whatsapp_covered_by_sms": True}
    db.flush()
    assert templates.add_starters(db, tenant.id, "en", "admin@example.com") > 0
    for t in db.scalars(select(MessageTemplate).where(MessageTemplate.tenant_id == tenant.id, MessageTemplate.channel == "whatsapp")):
        templates.approve(db, tenant.id, t.id, "admin@example.com")
        templates.register_whatsapp(db, tenant.id, t.id)
    return tenant


@pytest.fixture
def sent(monkeypatch):
    """What reaches the WhatsApp provider."""
    out = []

    def send(self, to, from_number, *, body="", content=None, ref=""):
        out.append({"to": to, "from": from_number, "body": body, "content": content})
        return f"WA-{len(out)}"

    for gateway in (whatsapp_send.mock.MockGateway, twilio_api.TwilioGateway):
        monkeypatch.setattr(gateway, "send", send)
    return out


@pytest.fixture
def twilio(monkeypatch):
    """A stand-in for Twilio's Content API. `answer["status"]` is what Meta says."""
    s, calls, answer = get_settings(), [], {"status": "unsubmitted", "rejection_reason": ""}
    for k, v in {"whatsapp_provider": "twilio", "twilio_account_sid": "AC1", "twilio_auth_token": "x"}.items():
        monkeypatch.setattr(s, k, v)

    def call(method, path, body=None):
        calls.append((method, path, body))
        if path == "":
            return {"sid": "HX" + "a" * 32}
        if method == "POST":
            answer["status"] = "received"
            return dict(answer)
        return {"whatsapp": dict(answer)}

    monkeypatch.setattr(twilio_api, "_call", call)
    return calls, answer


def _drafted(db, patient, channel="sms"):
    a = actions.create_action(db, patient, "outreach", priority=85, score=85, context="Away 200 days", channel=channel)
    templates.write_action(db, a.id)
    return a


def _approved(db, tenant, a):
    actions.set_channels(db, tenant.id, a.id, ["whatsapp"], "o@example.com")
    actions.approve(db, tenant.id, a.id, "o@example.com")


def _template(db, tenant, body="Hi {first_name}, we would love to see you at {clinic_name}. Reply and we will find a time."):
    return templates.service.create(db, tenant.id, purpose="reactivation", channel="whatsapp", language="en", level=5,
                                    key=templates.segments.UNIVERSAL, subject=None, body=body, by="admin@example.com")


# ---------- the card ----------

def test_a_clinic_without_whatsapp_sees_nothing_new(client, db, tenant, make_patient):
    a = _drafted(db, make_patient(phone=PHONE))
    assert set(a.drafts) == {"sms", "email", "call"}
    card = client.get("/api/today").json()["cards"][0]
    assert [c["key"] for c in card["channels"]] == ["sms", "email", "call"]
    r = client.post(f"/api/actions/{a.id}/channels", json={"channels": ["whatsapp"]})
    assert r.status_code == 409 and r.json()["detail"] == "WhatsApp is not connected"
    assert client.post("/api/actions/bulk-send", json={"channel": "whatsapp"}).status_code == 409


def test_card_offers_whatsapp_and_sends_the_approved_wording(client, db, connected, make_patient, sent):
    a = _drafted(db, make_patient(phone=PHONE, first_name="Zoé"))
    r = client.post(f"/api/actions/{a.id}/channels", json={"channels": ["whatsapp"]})
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["channel"] == "whatsapp" and "Zoé" in card["previews"][0]["text"]
    actions.approve(db, connected.id, a.id, "o@example.com")
    assert outreach.send_action(db, a.id, NOON) == "sent"

    sid, details = sent[0]["content"]
    tpl = db.get(MessageTemplate, a.template_id)
    assert sid == tpl.wa_sid and sent[0]["to"] == PHONE and sent[0]["from"] == SENDER
    # What Meta puts together is, letter for letter, what staff saw on the card.
    text = whatsapp_send.numbered(tpl.wa_body)
    for n, v in details.items():
        text = text.replace(f"{{{{{n}}}}}", v)
    assert text == a.draft_body
    msg = db.scalar(select(Message).where(Message.action_id == a.id))
    assert msg.channel == "whatsapp" and msg.body == a.draft_body + " Reply STOP to opt out."


def test_staff_cannot_change_the_wording(client, db, connected, make_patient, sent):
    a = _drafted(db, make_patient(phone=PHONE))
    client.post(f"/api/actions/{a.id}/channels", json={"channels": ["whatsapp"]})
    r = client.post(f"/api/actions/{a.id}/approve", json={"body": "Hello, my own words"})
    assert r.status_code == 409 and "exactly as approved" in r.json()["detail"]
    db.refresh(a)
    assert a.status == "awaiting_approval" and not a.edited and not sent


def test_text_and_whatsapp_together_let_staff_edit_the_text_only(db, connected, make_patient):
    a = _drafted(db, make_patient(phone=PHONE))
    actions.set_channels(db, connected.id, a.id, ["whatsapp", "sms"], "o@example.com")
    assert a.channel == "sms"  # the message that can be edited comes first
    r = actions.send_card(db, connected.id, a.id, "o@example.com", body="Hi Ana, my own words")
    assert r["sent"] == ["sms", "whatsapp"]
    wa = db.scalar(select(actions.Action).where(actions.Action.patient_id == a.patient_id, actions.Action.channel == "whatsapp"))
    assert wa.status == "approved" and wa.draft_body == a.drafts["whatsapp"]["body"]


def test_bulk_whatsapp_and_text_plus_email_stay_apart(client, db, connected, make_patient):
    _drafted(db, make_patient(phone=PHONE))
    _drafted(db, make_patient(phone="+16025551234"))
    bulk = client.get("/api/today").json()["bulk"]
    assert bulk["whatsapp"] == 1 and bulk["both"] == 2
    r = client.post("/api/actions/bulk-send", json={"channel": "whatsapp"}).json()
    assert r["sent"] == 1 and "US numbers" in r["skipped"][0]["reason"]


# ---------- consent ----------

def test_consent(db, connected, make_patient):
    p = make_patient(phone=PHONE)
    assert actions.whatsapp_block(p, connected) is None
    connected.settings = {**connected.settings, "whatsapp_covered_by_sms": False}
    assert actions.whatsapp_block(p, connected) == "no_whatsapp_consent"  # a yes to texts is not a yes to WhatsApp by itself
    p.whatsapp_opt_in = True
    assert actions.whatsapp_block(p, connected) is None
    p.phone = "+16025551234"
    assert actions.whatsapp_block(p, connected) == "whatsapp_us_number"


def test_stop_on_whatsapp_leaves_texts_alone_and_start_brings_it_back(client, db, connected, make_patient):
    p = make_patient(phone=PHONE)
    a = _drafted(db, p)
    _approved(db, connected, a)
    assert outreach.record_inbound_whatsapp(db, SENDER, PHONE, "STOP", "WA-in-1") == "opted_out"
    db.refresh(p)
    assert p.whatsapp_opted_out_at and p.sms_opt_in and p.sms_opted_out_at is None
    assert client.get(f"/api/conversations/{p.id}").json()["reply_channel"] == "sms"  # staff do not answer there any more
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "Hello?", "channel": "whatsapp"}).status_code == 409
    assert outreach.send_action(db, a.id, NOON) == "blocked:no_whatsapp_consent"  # approved before the STOP
    assert outreach.record_inbound_whatsapp(db, SENDER, PHONE, "START", "WA-in-2") == "opted_in"
    db.refresh(p)
    assert p.whatsapp_opt_in and actions.whatsapp_block(p, connected) is None


def test_quiet_hours_and_demo_mode_hold_for_whatsapp(db, connected, make_patient, sent):
    a = _drafted(db, make_patient(phone=PHONE))
    _approved(db, connected, a)
    assert outreach.send_action(db, a.id, NOON.replace(hour=5)) == "rescheduled" and not sent
    connected.settings = {**connected.settings, "demo_mode": True}
    assert outreach.send_action(db, a.id, NOON) == "blocked:demo_no_phone" and not sent
    b = _drafted(db, make_patient(phone="+32470123457"))
    connected.settings = {**connected.settings, "demo_phone": "+33699999999"}
    _approved(db, connected, b)
    assert outreach.send_action(db, b.id, NOON) == "sent" and [s["to"] for s in sent] == ["+33699999999"]


# ---------- answers ----------

def test_staff_answer_on_whatsapp_within_24_hours(client, db, connected, make_patient, sent):
    connected.settings = {**connected.settings, "quiet_hours_off": True}
    p = make_patient(phone=PHONE, sms_opt_in=False)
    outreach.record_inbound_whatsapp(db, SENDER, PHONE, "Do you have a place on Friday?", "WA-in-3")
    assert client.get(f"/api/conversations/{p.id}").json()["reply_channel"] == "whatsapp"
    r = client.post(f"/api/conversations/{p.id}/send", json={"text": "Yes, at 10.", "channel": "whatsapp"})
    assert r.status_code == 200, r.text
    assert sent[0]["body"] == "Yes, at 10." and sent[0]["content"] is None

    old = db.scalar(select(Message).where(Message.patient_id == p.id, Message.direction == "in"))
    old.created_at = datetime.now(timezone.utc) - timedelta(hours=25)
    db.flush()
    assert client.get(f"/api/conversations/{p.id}").json()["reply_channel"] == "sms"
    r = client.post(f"/api/conversations/{p.id}/send", json={"text": "Still there?", "channel": "whatsapp"})
    assert r.status_code == 409 and "24 hours" in r.json()["detail"] and len(sent) == 1


def test_webhook_tells_whatsapp_from_text(client, db, connected, make_patient):
    p = make_patient(phone=PHONE)
    r = client.post("/webhooks/twilio/sms", data={"To": f"whatsapp:{SENDER}", "From": f"whatsapp:{PHONE}", "Body": "Bonjour", "MessageSid": "SM-wa"})
    assert r.status_code == 200
    assert db.scalar(select(Message.channel).where(Message.patient_id == p.id)) == "whatsapp"


# ---------- Meta's approval ----------

def test_nothing_is_offered_before_meta_says_yes(db, tenant, make_patient, twilio):
    calls, meta = twilio
    tenant.whatsapp_from_number, tenant.settings = SENDER, {"whatsapp_covered_by_sms": True}
    a = _drafted(db, make_patient(phone=PHONE))
    t = _template(db, tenant)
    assert templates.approve(db, tenant.id, t.id, "admin@example.com") == [] and t.wa_status is None
    templates.register_whatsapp(db, tenant.id, t.id)
    assert t.wa_status == "pending"
    created = calls[0][2]
    assert created["types"]["twilio/text"]["body"] == (
        "Hi {{1}}, we would love to see you at {{2}}. Reply and we will find a time. Reply STOP to opt out.")
    assert created["variables"] == {"1": "Marie", "2": "Test Clinic"}  # made up, never a patient
    assert calls[-1][2]["category"] == "MARKETING"
    templates.fill_missing(db, a)
    assert "whatsapp" not in a.drafts

    meta["status"] = "approved"
    assert templates.refresh_whatsapp(db) == [] and t.wa_status == "pending"  # asked a moment ago
    t.wa_checked_at -= timedelta(minutes=11)
    db.flush()
    templates.refresh_whatsapp(db)
    db.refresh(a)
    assert t.wa_status == "approved" and a.drafts["whatsapp"]["template_id"] == str(t.id)


def test_a_message_meta_pauses_is_taken_off_the_cards_and_not_sent(db, tenant, make_patient, twilio, sent):
    _, meta = twilio
    tenant.whatsapp_from_number, tenant.settings = SENDER, {"whatsapp_covered_by_sms": True}
    t = _template(db, tenant)
    templates.approve(db, tenant.id, t.id, "admin@example.com")
    templates.register_whatsapp(db, tenant.id, t.id)
    meta["status"] = "approved"
    templates.register_whatsapp(db, tenant.id, t.id)
    waiting, approved = _drafted(db, make_patient(phone=PHONE)), _drafted(db, make_patient(phone="+32470123457"))
    _approved(db, tenant, approved)
    meta["status"] = "paused"
    _, ids = templates.register_whatsapp(db, tenant.id, t.id)
    assert ids == [waiting.id]
    assert outreach.send_action(db, approved.id, NOON) == "picked_again" and not sent


def test_the_old_version_stays_in_use_until_meta_approves_the_new_one(db, tenant, twilio):
    _, meta = twilio
    old = _template(db, tenant)
    templates.approve(db, tenant.id, old.id, "a")
    templates.register_whatsapp(db, tenant.id, old.id)
    old.wa_status = "approved"
    meta["status"] = "unsubmitted"
    new = templates.service.edit(db, tenant.id, old.id, subject=None, body="Hi {first_name}, the team at {clinic_name} thinks of you. Reply and we will find a time.", by="a")
    templates.approve(db, tenant.id, new.id, "a")
    templates.register_whatsapp(db, tenant.id, new.id)
    assert (old.status, new.wa_status) == ("approved", "pending")
    meta["status"] = "approved"
    templates.register_whatsapp(db, tenant.id, new.id)
    assert (old.status, new.wa_status) == ("retired", "approved")


def test_twilio_trouble_keeps_the_approval_and_can_be_tried_again(client, db, tenant, monkeypatch, twilio):
    good = twilio_api._call

    def broken(*a, **k):
        raise whatsapp_send.ContentError("Twilio said: no")

    t = _template(db, tenant)
    monkeypatch.setattr(twilio_api, "_call", broken)
    r = client.post(f"/api/admin/clinics/{tenant.id}/templates/{t.id}/approve")
    assert r.status_code == 200 and r.json()["wa_status"] == "error" and t.status == "approved"
    monkeypatch.setattr(twilio_api, "_call", good)
    assert client.post(f"/api/admin/clinics/{tenant.id}/templates/{t.id}/whatsapp").json()["wa_status"] == "pending"


def test_a_message_approved_in_test_mode_is_asked_again_when_whatsapp_goes_live(client, db, connected, make_patient, request, sent):
    a = _drafted(db, make_patient(phone=PHONE))
    _approved(db, connected, a)
    waiting = _drafted(db, make_patient(phone="+32470123457"))
    assert "whatsapp" in waiting.drafts
    calls, _ = request.getfixturevalue("twilio")
    assert outreach.send_action(db, a.id, NOON) == "picked_again" and not sent  # its id means nothing to Twilio
    for _ in range(5):
        templates.refresh_whatsapp(db)
    left = db.scalars(select(MessageTemplate).where(MessageTemplate.channel == "whatsapp", MessageTemplate.status == "approved")).all()
    assert calls and left and all(t.wa_status != "approved" and not t.wa_sid.startswith("mock-") for t in left)


def test_the_admin_sees_what_whatsapp_refused(client, db, tenant, twilio):
    _, meta = twilio
    t = _template(db, tenant)
    client.post(f"/api/admin/clinics/{tenant.id}/templates/{t.id}/approve")
    meta.update(status="rejected", rejection_reason="Too promotional")
    client.post(f"/api/admin/clinics/{tenant.id}/templates/{t.id}/whatsapp")
    [row] = client.get(f"/api/admin/clinics/{tenant.id}/templates").json()["whatsapp_stopped"]
    assert row["wa_status"] == "rejected" and row["wa_reason"] == "Too promotional"


@pytest.mark.parametrize("body, why", [
    ("{first_name}, come back to {clinic_name}. We would love to see you.", "start with a detail"),
    ("Hi {first_name}, it is time to visit {clinic_name} {booking_link} and we hope to see you", "words between"),
    ("Hi {first_name}, we miss you.\n\nThe team at {clinic_name} would love to see you.", "empty lines"),
])
def test_wording_meta_turns_down_is_caught_early(db, tenant, body, why):
    with pytest.raises(templates.TemplateError, match=why):
        _template(db, tenant, body)


# ---------- setup ----------

def test_connect_and_disconnect(client, db, tenant):
    assert client.get("/api/whatsapp").json()["number"] is None
    row = {c["key"]: c for c in client.get("/api/connections").json()["channels"]}["whatsapp"]
    assert row["status_label"] == "Not connected" and row["connected"] is False
    assert client.put("/api/whatsapp", json={"number": "0612"}).status_code == 400
    r = client.put("/api/whatsapp", json={"number": "+33 6 44 60 00 01", "covered_by_sms": True})
    assert r.status_code == 200 and r.json()["number"] == SENDER and r.json()["covered_by_sms"]
    r = client.put("/api/whatsapp", json={"number": None, "covered_by_sms": True})
    assert r.json()["number"] is None


def test_a_sender_belongs_to_one_clinic(client, db, tenant):
    from app.modules.tenancy import create_tenant_with_owner

    create_tenant_with_owner(db, "Other", "", "other@example.com", "O").whatsapp_from_number = SENDER
    db.flush()
    assert client.put("/api/whatsapp", json={"number": SENDER}).status_code == 409


def test_twilio_gets_the_right_fields(monkeypatch, twilio):
    from types import SimpleNamespace

    out = []
    client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: out.append(k) or SimpleNamespace(sid="SM1")))
    monkeypatch.setattr("twilio.rest.Client", lambda *a, **k: client)
    p = twilio_api.TwilioGateway()
    monkeypatch.setattr(get_settings(), "twilio_messaging_service_sid", "")
    p.send(PHONE, SENDER, content=("HX1", {"1": "Zoé"}))
    p.send(PHONE, SENDER, body="Yes")
    assert out == [{"to": f"whatsapp:{PHONE}", "from_": f"whatsapp:{SENDER}", "content_sid": "HX1", "content_variables": '{"1": "Zoé"}'},
                   {"to": f"whatsapp:{PHONE}", "from_": f"whatsapp:{SENDER}", "body": "Yes"}]


def test_eu_rules_on_whatsapp(db, connected, make_patient, sent, monkeypatch):
    monkeypatch.setattr(get_settings(), "region", "eu")
    connected.sms_from_number = "Clinique"  # texts carry a web link, the approved WhatsApp wording must not change
    a = _drafted(db, make_patient(phone=PHONE))
    _approved(db, connected, a)
    assert outreach.send_action(db, a.id, NOON + timedelta(days=6)) == "rescheduled" and not sent  # a Sunday
    assert outreach.send_action(db, a.id, NOON + timedelta(days=7)) == "sent"
    assert db.scalar(select(Message).where(Message.action_id == a.id)).body == a.draft_body + " Reply STOP to opt out."
