"""WhatsApp straight from Meta: keys from the admin panel, sending, Meta's approvals, incoming messages, moving between providers."""

import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.modules import actions, outreach, templates
from app.modules.outreach import Message
from app.modules.whatsapp_connect import WhatsAppAccount
from app.modules.whatsapp_send import meta, service
from app.modules.whatsapp_send.models import WhatsAppApp, WhatsAppProvider
from tests.test_whatsapp import NOON, PHONE, _approved, _drafted, _template, client  # noqa: F401

APP, SECRET, TOKEN, WABA, SENDER_ID, NUMBER = "1234567890", "app-secret", "EAAtoken", "555000111", "777000222", "+33644600009"
SITE, HOOK = "https://eu.example.test", "https://eu.example.test/webhooks/whatsapp/meta"  # this site
APP_URL = "https://us.example.test/webhooks/whatsapp/meta"  # the Meta app's one callback URL: the other site


class FakeMeta:
    """Answers like graph.facebook.com. `calls` is what it was asked."""

    def __init__(self):
        self.calls, self.templates, self.fail = [], {}, None
        self.status, self.scopes, self.expires, self.shown = "PENDING", list(meta.SCOPES), 0, "+33 6 44 60 00 09"
        # Webhook routing: the override of the account and of the number, and whether the app is subscribed.
        self.override, self.phone_override, self.subscribed = None, None, False
        self.override_fails, self.override_ignored, self.health = False, False, "AVAILABLE"
        self.app_url = APP_URL  # the app's own callback URL
        self.on_app = False  # is the number on the WhatsApp Business app
        self.errors, self.granular = {}, None  # {(method, path): (http status, code)}, debug_token's granular_scopes

    def request(self, method, url, params=None, json=None, headers=None, timeout=None):
        path = url.removeprefix(f"https://graph.facebook.com/{get_settings().meta_graph_version}/")
        self.calls.append((method, path, params or {}, json, (headers or {}).get("Authorization")))
        code, out = self.answer(method, path, params or {}, json)
        return httpx.Response(code, json=out)

    def answer(self, method, path, params, body):
        if self.fail:
            return 400, {"error": {"code": self.fail, "message": "no"}}
        if (method, path) in self.errors:
            status, code = self.errors[method, path]
            return status, {"error": {"code": code, "message": "no"}}
        if path == APP:
            return 200, {"name": "Avishkar"}
        if path == "debug_token":
            found = {"is_valid": True, "app_id": APP, "scopes": self.scopes, "expires_at": self.expires}
            return 200, {"data": {**found, **({"granular_scopes": self.granular} if self.granular else {})}}
        if path == f"{WABA}/phone_numbers":
            return 200, {"data": [{"id": SENDER_ID, "display_phone_number": self.shown, "verified_name": "Clinique Test", "quality_rating": "GREEN"}]}
        if path == f"{WABA}/subscribed_apps":
            if method == "GET":
                ours = {"whatsapp_business_api_data": {"id": APP, "name": "Avishkar"}}
                return 200, {"data": [ours] if self.subscribed else []}
            if method == "DELETE":
                self.subscribed, self.override = False, None
            elif body:  # with an override
                if self.override_fails or not self.subscribed:
                    return 400, {"error": {"code": 100, "message": "callback verification failed"}}
                if not self.override_ignored:
                    self.override = body["override_callback_uri"]
            else:
                self.subscribed, self.override = True, None
            return 200, {"success": True}
        if path == SENDER_ID and params.get("fields") == "webhook_configuration":
            found = {"application": self.app_url, "whatsapp_business_account": self.override, "phone_number": self.phone_override}
            return 200, {"webhook_configuration": {k: v for k, v in found.items() if v}}
        if path == SENDER_ID and params.get("fields") == "is_on_biz_app,platform_type":
            return 200, {"is_on_biz_app": self.on_app, "platform_type": "CLOUD_API"}
        if path == SENDER_ID:
            return 200, {"health_status": {"can_send_message": self.health}, "quality_rating": "YELLOW"}
        if path == f"{SENDER_ID}/register":
            return 200, {"success": True}
        if path == f"{WABA}/message_templates" and method == "POST":
            key = (body["name"], body["language"])
            if key in self.templates:
                return 400, {"error": {"code": 100, "error_subcode": meta.ALREADY_THERE, "message": "exists"}}
            self.templates[key] = self.status
            return 200, {"id": "9", "status": self.status, "category": "MARKETING"}
        if path == f"{WABA}/message_templates":
            return 200, {"data": [{"id": "9", "name": n, "language": lang, "status": st, "rejected_reason": "INVALID_FORMAT" if st == "REJECTED" else "NONE",
                                   "components": [{"type": "BODY", "text": "x", "example": {"body_text": [["Marie"]]}}]}
                                  for (n, lang), st in self.templates.items() if params.get("name", n) in n]}
        if path == f"{SENDER_ID}/messages":
            return 200, {"messages": [{"id": f"wamid.HBgL{len(self.calls)}.abc=="}]}
        return 404, {"error": {"code": 803, "message": path}}

    def approve_all(self):
        self.status = "APPROVED"
        self.templates = dict.fromkeys(self.templates, "APPROVED")

    def sent(self):
        return [body for method, path, _, body, _ in self.calls if path.endswith("/messages")]


@pytest.fixture
def graph(monkeypatch):
    fake = FakeMeta()
    monkeypatch.setattr(meta.httpx, "request", fake.request)
    monkeypatch.setattr(get_settings(), "public_base_url", SITE)
    return fake


@pytest.fixture
def app_saved(client, graph):  # noqa: F811
    r = client.put("/api/admin/whatsapp/app", json={"app_id": APP, "app_secret": SECRET})
    assert r.status_code == 200, r.text
    return r.json()


def _connect(client, tenant, **over):  # noqa: F811
    return client.put(f"/api/admin/whatsapp/clinics/{tenant.id}/meta", json={"account_ref": WABA, "sender_ref": SENDER_ID, "token": TOKEN, **over})


@pytest.fixture
def on_meta(client, db, tenant, app_saved):  # noqa: F811
    assert _connect(client, tenant).status_code == 200
    tenant.settings = {**(tenant.settings or {}), "whatsapp_covered_by_sms": True}
    db.flush()
    return tenant


@pytest.fixture
def wording(db, on_meta, graph):
    t = _template(db, on_meta)
    templates.approve(db, on_meta.id, t.id, "admin@example.com")
    templates.register_whatsapp(db, on_meta.id, t.id)
    graph.approve_all()
    templates.register_whatsapp(db, on_meta.id, t.id)
    assert t.wa_status == "approved"
    return t


def _hook(client, field, value, secret=SECRET, waba=WABA):  # noqa: F811
    raw = json.dumps({"object": "whatsapp_business_account", "entry": [{"id": waba, "changes": [{"field": field, "value": value}]}]}).encode()
    return client.post("/webhooks/whatsapp/meta", content=raw,
                       headers={"x-hub-signature-256": "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()})


def _msg(text="Oui, mardi ?", mid="wamid.in1", at=None, **over):
    return {"metadata": {"phone_number_id": SENDER_ID}, "messages": [
        {"from": PHONE[1:], "id": mid, "timestamp": str(int(at or time.time())), "type": "text", "text": {"body": text}, **over}]}


# ---------- keys ----------

def test_keys_are_checked_encrypted_and_never_shown(client, db, tenant, graph, app_saved):  # noqa: F811
    assert app_saved["name"] == "Avishkar" and app_saved["verify_token"]
    r = _connect(client, tenant)
    assert r.status_code == 200 and r.json()["provider"] == "meta" and r.json()["number"] == NUMBER == tenant.whatsapp_from_number
    assert ("POST", f"{WABA}/subscribed_apps") in [c[:2] for c in graph.calls]
    page = client.get("/api/admin/whatsapp").text
    assert SECRET not in page and TOKEN not in page and SENDER_ID in page
    row, app = db.scalar(select(WhatsAppAccount)), db.get(WhatsAppApp, "meta")
    assert TOKEN not in row.token_enc and SECRET not in app.secrets_enc
    # Empty means: keep the saved one.
    assert _connect(client, tenant, token="").status_code == 200
    again = client.put("/api/admin/whatsapp/app", json={"app_id": APP}).json()
    assert again["verify_token"] == app_saved["verify_token"]


def test_wrong_keys_change_nothing(client, db, tenant, graph):  # noqa: F811
    assert "Save the Meta app first" in _connect(client, tenant).json()["detail"]
    client.put("/api/admin/whatsapp/app", json={"app_id": APP, "app_secret": SECRET})
    graph.scopes = ["whatsapp_business_messaging"]
    assert "whatsapp_business_management" in _connect(client, tenant).json()["detail"]
    graph.scopes = list(meta.SCOPES)
    assert "not in this WhatsApp Business Account" in _connect(client, tenant, sender_ref="99999999").json()["detail"]
    graph.fail = 190
    assert "access token does not work" in _connect(client, tenant).json()["detail"]
    assert db.scalar(select(WhatsAppAccount)) is None and tenant.whatsapp_from_number is None


def test_a_number_belongs_to_one_clinic(client, db, on_meta):  # noqa: F811
    from app.modules.tenancy import create_tenant_with_owner

    other = create_tenant_with_owner(db, "Other", "", "other@example.com", "O")
    assert _connect(client, other).status_code == 409


def test_the_page_warns_before_a_short_token_ends(client, tenant, graph, app_saved):  # noqa: F811
    graph.expires = int(time.time()) + 3600
    assert _connect(client, tenant).json()["meta"]["token_ends_soon"] is True
    row = client.get("/api/admin/whatsapp").json()["clinics"][0]
    assert row["problem"] is None
    graph.expires = int(time.time()) - 5
    _connect(client, tenant)
    assert "expired" in client.get("/api/admin/whatsapp").json()["clinics"][0]["problem"]


def test_send_a_test_message(client, on_meta, graph):  # noqa: F811
    url = f"/api/admin/whatsapp/clinics/{on_meta.id}/test"
    assert client.post(url, json={"to": PHONE}).status_code == 409  # nothing approved yet
    graph.templates = {("hello_world", "en_US"): "APPROVED", ("rappel", "fr"): "APPROVED"}
    assert client.post(url, json={"to": PHONE}).json()["message"] == "rappel"  # hello_world is for test numbers only
    assert graph.sent()[-1]["template"]["components"][0]["parameters"] == [{"type": "text", "text": "Marie"}]
    graph.shown = "+1 555 010 0100"
    _connect(client, on_meta)
    assert client.post(url, json={"to": PHONE}).json()["message"] == "hello_world"
    graph.fail = 131030
    assert "API Setup" in client.post(url, json={"to": PHONE}).json()["detail"]


# ---------- approval and sending ----------

def test_meta_is_asked_with_numbered_places_and_sends_by_name(db, on_meta, wording, graph, make_patient):
    asked = next(c[3] for c in graph.calls if c[:2] == ("POST", f"{WABA}/message_templates"))
    assert asked["category"] == "MARKETING" and asked["components"] == [{
        "type": "BODY", "text": "Hi {{1}}, we would love to see you at {{2}}. Reply and we will find a time. Reply STOP to opt out.",
        "example": {"body_text": [["Marie", "Test Clinic"]]}}]
    assert wording.wa_sid == f"{asked['name']}/en" and wording.wa_account == f"meta:{WABA}"

    a = _drafted(db, make_patient(phone=PHONE, first_name="Zoé"))
    _approved(db, on_meta, a)
    assert outreach.send_action(db, a.id, NOON) == "sent"
    sent = graph.sent()
    assert sent[0].pop("biz_opaque_callback_data") == str(db.scalar(select(Message.id).where(Message.action_id == a.id)))
    assert sent == [{"messaging_product": "whatsapp", "recipient_type": "individual", "to": PHONE, "type": "template", "template": {
        "name": asked["name"], "language": {"code": "en"},
        "components": [{"type": "body", "parameters": [{"type": "text", "text": "Zoé"}, {"type": "text", "text": "Test Clinic"}]}]}}]
    call = graph.calls[-1]
    assert call[4] == f"Bearer {TOKEN}" and call[2]["appsecret_proof"] == hmac.new(SECRET.encode(), TOKEN.encode(), hashlib.sha256).hexdigest()
    assert db.scalar(select(Message).where(Message.action_id == a.id)).provider == "meta"


def test_errors_are_sorted_into_try_again_and_give_up(on_meta, db, graph):
    gw = service.gateway(db, on_meta)
    for code, permanent in ((131026, True), (190, True), (130429, False), (131016, False)):
        graph.fail = code
        with pytest.raises(outreach.service.ProviderError) as e:
            gw.send(PHONE, None, body="Hi")
        assert e.value.permanent is permanent and str(e.value) == f"Meta {code}"


def test_an_answer_that_got_lost_is_not_an_error(db, on_meta, graph):
    t = _template(db, on_meta)
    templates.approve(db, on_meta.id, t.id, "a")
    graph.templates[(f"{t.purpose}_{t.language}_{t.id.hex}", "en")] = "REJECTED"
    templates.register_whatsapp(db, on_meta.id, t.id)
    assert (t.wa_status, t.wa_reason) == ("rejected", "Invalid format")


def test_a_wording_deleted_at_meta_can_be_sent_again(db, on_meta, wording, graph):
    graph.templates.clear()
    templates.register_whatsapp(db, on_meta.id, wording.id)
    assert wording.wa_status == "error" and wording.wa_sid is None
    templates.register_whatsapp(db, on_meta.id, wording.id)
    assert wording.wa_status == "approved"


# ---------- webhook ----------

def test_meta_checks_the_address_with_our_token(client, app_saved):  # noqa: F811
    q = {"hub.mode": "subscribe", "hub.challenge": "42", "hub.verify_token": app_saved["verify_token"]}
    assert client.get("/webhooks/whatsapp/meta", params=q).text == "42"
    assert client.get("/webhooks/whatsapp/meta", params={**q, "hub.verify_token": "x"}).status_code == 403


def test_without_keys_every_webhook_call_is_refused(client, db):  # noqa: F811
    assert client.get("/webhooks/whatsapp/meta", params={"hub.mode": "subscribe", "hub.verify_token": ""}).status_code == 403
    assert _hook(client, "messages", _msg(), secret="").status_code == 503


def test_a_patients_message_arrives_once(client, db, on_meta, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    assert _hook(client, "messages", _msg(), secret="wrong").status_code == 403
    long_ago = time.time() - 30 * 3600
    for _ in range(2):
        assert _hook(client, "messages", _msg(at=long_ago)).status_code == 200
    [m] = db.scalars(select(Message).where(Message.patient_id == p.id)).all()
    assert (m.direction, m.provider, m.body) == ("in", "meta", "Oui, mardi ?")
    # Meta told us late. The 24 hours to answer freely count from when the patient wrote.
    assert not outreach.service.whatsapp_window_open(db, p.id, datetime.now(timezone.utc))


def test_photos_show_up_and_reactions_do_not(client, db, on_meta, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    _hook(client, "messages", _msg(mid="a", type="image", image={"id": "1", "caption": "Ma peau"}))
    _hook(client, "messages", _msg(mid="b", type="reaction", reaction={"emoji": "x"}))
    hidden = _msg(mid="c")
    del hidden["messages"][0]["from"]
    assert _hook(client, "messages", hidden).status_code == 200
    assert [m.body for m in db.scalars(select(Message).where(Message.patient_id == p.id))] == ["[image] Ma peau"]


def test_stop_and_the_switch_in_whatsapp(client, db, on_meta, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)

    def blocked():
        db.refresh(p)
        return outreach.check_eligibility(db, on_meta, p, "whatsapp", NOON)

    assert blocked() is None
    _hook(client, "messages", _msg("STOP"))
    assert blocked() == "no_whatsapp_consent" and p.sms_opted_out_at is None
    _hook(client, "messages", _msg("START", mid="wamid.in2"))
    assert blocked() is None


def test_receipts_find_ids_with_a_dot(client, db, on_meta, wording, make_patient):  # noqa: F811
    a = _drafted(db, make_patient(phone=PHONE))
    _approved(db, on_meta, a)
    outreach.send_action(db, a.id, NOON)
    m = db.scalar(select(Message).where(Message.action_id == a.id))
    _hook(client, "messages", {"statuses": [{"id": m.provider_message_id, "status": "read"}]})
    assert m.status == "delivered"
    _hook(client, "messages", {"statuses": [{"id": m.provider_message_id, "status": "failed", "errors": [{"code": 131049}]}]})
    assert (m.status, m.error) == ("failed", "Meta 131049")


def test_what_the_clinic_types_on_its_phone(client, db, on_meta, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    _hook(client, "messages", _msg("Can I come on Tuesday?", at=time.time() - 60))
    outreach.process_inbound(db, db.scalar(select(Message.id).where(Message.patient_id == p.id)))
    card = db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id, actions.Action.kind == "reply_followup"))
    assert card.status == "awaiting_approval"
    echo = {"metadata": {"phone_number_id": SENDER_ID}, "message_echoes": [
        {"from": NUMBER[1:], "to": PHONE[1:], "id": "wamid.e1", "timestamp": str(int(time.time())), "type": "text", "text": {"body": "Yes, 3 pm"}}]}
    for _ in range(2):
        assert _hook(client, "smb_message_echoes", echo).status_code == 200
    db.refresh(card)
    assert card.status == "done"
    page = client.get(f"/api/conversations/{p.id}").json()
    assert [(m["direction"], m["sender"]) for m in page["messages"]] == [("in", "Patient"), ("out", "Sent from the clinic's phone")]
    # Someone who is not a patient: nothing is kept.
    before = db.query(Message).count()
    echo["message_echoes"][0] |= {"to": "33699999999", "id": "wamid.e2"}
    _hook(client, "smb_message_echoes", echo)
    assert db.query(Message).count() == before


def test_meta_tells_when_a_wording_or_the_account_stops(client, db, on_meta, wording, monkeypatch, make_patient):  # noqa: F811
    from app.modules.whatsapp_connect import router as hooks

    asked = []
    monkeypatch.setattr(hooks.actions, "request_analysis", lambda ids, again: asked.extend(ids))
    a = _drafted(db, make_patient(phone=PHONE))
    name, language = wording.wa_sid.split("/")
    value = {"event": "PAUSED", "message_template_name": name, "message_template_language": language, "reason": "NONE"}
    _hook(client, "message_template_status_update", value, waba="123")  # another account
    assert wording.wa_status == "approved"
    _hook(client, "message_template_status_update", value)
    assert wording.wa_status == "paused" and asked == [a.id]

    gone = {"event": "PARTNER_REMOVED", "waba_info": {"waba_id": WABA}}
    _hook(client, "account_update", gone)
    assert "disconnected this number" in client.get("/api/admin/whatsapp").json()["clinics"][0]["problem"]
    assert client.get("/api/whatsapp").json()["needs_admin"] is True
    _hook(client, "account_update", {"event": "ACCOUNT_RECONNECTED", "waba_info": {"waba_id": WABA}})
    assert client.get("/api/admin/whatsapp").json()["clinics"][0]["problem"] is None


# ---------- moving between providers ----------

def test_another_provider_means_asking_again(client, db, on_meta, wording, graph, make_patient):  # noqa: F811
    url = f"/api/admin/whatsapp/clinics/{on_meta.id}/provider"
    a = _drafted(db, make_patient(phone=PHONE))
    _approved(db, on_meta, a)
    assert client.put(url, json={"provider": "twilio"}).json()["number"] is None  # Meta's number does not move along
    on_meta.whatsapp_from_number = "+33644600001"
    db.flush()
    sent = len(graph.sent())
    assert outreach.send_action(db, a.id, NOON) == "picked_again" and len(graph.sent()) == sent
    assert "whatsapp" not in _drafted(db, make_patient(phone="+32470123457")).drafts

    assert client.put(url, json={"provider": "meta"}).json()["number"] == NUMBER  # the keys were kept
    assert "whatsapp" in _drafted(db, make_patient(phone="+32470123458")).drafts  # and Meta's approval still counts


def test_a_clinic_that_moves_to_meta_gets_its_messages_approved_there(client, db, tenant, graph, app_saved, make_patient):  # noqa: F811
    tenant.whatsapp_from_number, tenant.settings = "+33644600001", {"whatsapp_covered_by_sms": True}
    t = _template(db, tenant)
    templates.approve(db, tenant.id, t.id, "a")
    templates.register_whatsapp(db, tenant.id, t.id)
    assert t.wa_account == "mock"
    card = _drafted(db, make_patient(phone=PHONE))
    _connect(client, tenant)
    s = client.get("/api/whatsapp").json()
    assert (s["messages_ready"], s["messages_waiting"]) == (0, 1)
    assert templates.refresh_whatsapp(db) == [card.id]
    assert (t.wa_account, t.wa_status) == (f"meta:{WABA}", "pending")
    graph.approve_all()
    t.wa_checked_at -= timedelta(minutes=11)
    db.flush()
    templates.refresh_whatsapp(db)
    assert t.wa_status == "approved" and client.get("/api/whatsapp").json()["messages_ready"] == 1


def test_removing_the_keys(client, db, on_meta):  # noqa: F811
    r = client.delete(f"/api/admin/whatsapp/clinics/{on_meta.id}")
    assert r.json()["provider"] == get_settings().whatsapp_provider and r.json()["meta"] is None
    row = db.scalars(select(WhatsAppAccount)).one()  # kept as history, without the token
    assert row.status == "disconnected" and row.token_enc is None and on_meta.whatsapp_from_number is None
    assert db.get(WhatsAppProvider, on_meta.id) is None


def test_the_clinic_switches_it_on_and_off_but_does_not_change_the_number(client, on_meta):  # noqa: F811
    s = client.get("/api/whatsapp").json()
    assert (s["mode"], s["number"], s["managed_number"], s["webhook_url"]) == ("meta", NUMBER, NUMBER, None)
    assert client.put("/api/whatsapp", json={"number": "+33644600001"}).status_code == 409
    assert client.put("/api/whatsapp", json={"number": None}).json()["number"] is None
    assert client.put("/api/whatsapp", json={"number": NUMBER}).json()["number"] == NUMBER


# ---------- the admin panel and Connect WhatsApp share one account ----------

@pytest.fixture
def mock_connect(monkeypatch):
    monkeypatch.setattr(get_settings(), "whatsapp_connect_mode", "mock")


def _sign_in(client, n=1):  # noqa: F811
    return client.post("/api/whatsapp/connect", json={"code": "mock-ok", "waba_id": f"mock-waba-{n}", "phone_number_id": f"mock-phone-{n}"})


def _card(client):  # noqa: F811
    return next(c for c in client.get("/api/connections").json()["channels"] if c["key"] == "whatsapp")


def test_after_connect_whatsapp_the_clinic_sends_from_that_number(client, db, tenant, mock_connect, make_patient):  # noqa: F811
    assert _card(client)["setup"] == "connect" and _card(client)["state"] == "not_connected"
    assert _sign_in(client).json()["state"] == "connected"
    assert tenant.whatsapp_from_number == "+15550100001" and _card(client)["setup"] == "connect"
    row = client.get("/api/admin/whatsapp").json()["clinics"][0]
    assert (row["provider"], row["number"], row["meta"]["account_ref"]) == ("meta", "+15550100001", "mock-waba-1")
    # The owner confirms consent there, without changing the number.
    assert client.put("/api/whatsapp", json={"number": "+15550100001", "covered_by_sms": True}).json()["covered_by_sms"] is True
    t = _template(db, tenant)
    templates.approve(db, tenant.id, t.id, "a")
    templates.register_whatsapp(db, tenant.id, t.id)
    a = _drafted(db, make_patient(phone=PHONE))
    _approved(db, tenant, a)
    assert outreach.send_action(db, a.id, NOON) == "sent"  # pretend Meta: nothing leaves the computer
    assert client.post("/api/whatsapp/connect/disconnect").json() == {"state": "not_connected"}
    assert tenant.whatsapp_from_number is None and db.get(WhatsAppProvider, tenant.id) is None


def test_an_admin_sees_and_can_replace_what_the_owner_connected(client, db, tenant, mock_connect, app_saved):  # noqa: F811
    _sign_in(client)
    r = _connect(client, tenant)
    assert r.status_code == 200 and r.json()["number"] == NUMBER
    row = db.scalars(select(WhatsAppAccount)).one()  # the same row, so there is never a second truth
    assert (row.waba_id, row.phone_number_id, row.status) == (WABA, SENDER_ID, "connected")
    assert client.get("/api/whatsapp/connect").json()["phone_number_id"] == SENDER_ID
    assert _card(client)["setup"] == "number"  # the clinic switches it on and off, the admin owns the keys


def test_an_admins_provider_wins_over_a_saved_meta_account(client, db, tenant, mock_connect):  # noqa: F811
    _sign_in(client)
    url = f"/api/admin/whatsapp/clinics/{tenant.id}/provider"
    assert client.put(url, json={"provider": "twilio"}).json()["number"] is None
    assert client.post("/api/whatsapp/connect/retry", json={}).json()["state"] == "connected"
    assert client.get("/api/admin/whatsapp").json()["clinics"][0]["provider"] == "twilio"
    assert client.put(url, json={"provider": "meta"}).json()["number"] == "+15550100001"


def test_a_number_another_clinic_sends_from_cannot_be_connected(client, db, mock_connect):  # noqa: F811
    from app.modules.tenancy import create_tenant_with_owner

    create_tenant_with_owner(db, "Other", "", "other@example.com", "O").whatsapp_from_number = "+15550100001"
    db.flush()
    assert _sign_in(client).status_code == 409


def test_keys_on_the_server_win_and_are_not_shown(client, db, tenant, graph, app_saved, monkeypatch):  # noqa: F811
    for k, v in (("meta_app_id", APP), ("meta_app_secret", "server-secret"), ("meta_webhook_verify_token", "server-verify")):
        monkeypatch.setattr(get_settings(), k, v)
    r = client.get("/api/admin/whatsapp")
    assert r.json()["app"]["on_server"] is True and "server-secret" not in r.text and "server-verify" not in r.text
    assert client.put("/api/admin/whatsapp/app", json={"app_id": APP, "app_secret": "x"}).status_code == 409
    assert _hook(client, "messages", _msg(), secret=SECRET).status_code == 403
    assert _hook(client, "messages", _msg(), secret="server-secret").status_code == 200
    q = {"hub.mode": "subscribe", "hub.challenge": "42", "hub.verify_token": "server-verify"}
    assert client.get("/webhooks/whatsapp/meta", params=q).text == "42"


def test_a_late_stop_reaches_the_clinic_that_disconnected(client, db, on_meta, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    client.delete(f"/api/admin/whatsapp/clinics/{on_meta.id}")
    assert _hook(client, "messages", _msg("STOP")).status_code == 200
    db.refresh(p)
    assert p.whatsapp_opted_out_at is not None


# ---------- the rules every channel follows ----------

def test_stop_is_on_the_opt_out_list_and_in_the_history(client, db, on_meta, make_patient):  # noqa: F811
    from app.modules import patients

    p = make_patient(phone=PHONE)
    _hook(client, "messages", _msg("STOP"))
    assert patients.opted_out(db, on_meta.id, "whatsapp", PHONE) and not patients.opted_out(db, on_meta.id, "sms", PHONE)
    seen = client.get(f"/api/patients/{p.id}/consent").json()
    assert seen["whatsapp"]["opted_out_at"] and seen["sms"]["opted_out_at"] is None
    assert [(h["channel"], h["granted"], h["source"]) for h in seen["history"]][:1] == [("whatsapp", False, "reply")]
    # A stranger's STOP counts for the record that is imported later.
    stranger = "+33698765432"
    late = _msg("STOP", mid="wamid.x")
    late["messages"][0]["from"] = stranger[1:]
    _hook(client, "messages", late)
    new = patients.upsert_patient(db, on_meta.id, "csv", "new", first_name="A", last_name="B", phone=stranger, sms_opt_in=True)
    assert new.whatsapp_opted_out_at is not None and new.sms_opt_in
    assert outreach.check_eligibility(db, on_meta, new, "whatsapp", NOON) == "no_whatsapp_consent"


def test_staff_can_record_a_whatsapp_stop(client, db, on_meta, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    assert client.get(f"/api/patients/{p.id}/consent").json()["whatsapp"]["allowed"] is True
    assert client.post(f"/api/patients/{p.id}/opt-out", json={"channel": "whatsapp"}).status_code == 200
    assert client.get(f"/api/patients/{p.id}/consent").json()["whatsapp"]["allowed"] is False


def test_paused_means_whatsapp_too(client, db, on_meta, wording, graph, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    a = _drafted(db, p)
    _approved(db, on_meta, a)
    on_meta.settings = {**on_meta.settings, "sending_paused": True}
    db.flush()
    assert outreach.send_action(db, a.id, NOON) == "paused" and not graph.sent()
    _hook(client, "messages", _msg())
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "Hi", "channel": "whatsapp"}).status_code == 409


def test_a_medicine_name_is_asked_about_on_whatsapp_too(client, db, on_meta, graph, make_patient):  # noqa: F811
    on_meta.settings = {**on_meta.settings, "quiet_hours_off": True}
    p = make_patient(phone=PHONE)
    _hook(client, "messages", _msg())
    body = {"text": "Your Botox visit is at 3 pm", "channel": "whatsapp"}
    assert client.post(f"/api/conversations/{p.id}/send", json=body).status_code == 428 and not graph.sent()
    assert client.post(f"/api/conversations/{p.id}/send", json={**body, "confirm_medicine": True}).status_code == 200


def test_delivered_messages_get_a_price(client, db, on_meta, wording, make_patient):  # noqa: F811
    from decimal import Decimal

    from app.modules import whatsapp

    whatsapp.set_rate(db, on_meta.id, "BE", "marketing", "EUR", Decimal("0.0712"))
    a = _drafted(db, make_patient(phone=PHONE))
    _approved(db, on_meta, a)
    outreach.send_action(db, a.id, NOON)
    m = db.scalar(select(Message).where(Message.action_id == a.id))
    _hook(client, "messages", {"statuses": [{"id": m.provider_message_id, "status": "delivered"}]})
    assert (m.wa_category, m.wa_country, m.wa_cost) == ("marketing", "BE", Decimal("0.0712"))


def test_no_patient_name_in_the_activity_log(client, db, on_meta, wording, make_patient):  # noqa: F811
    from app.modules import audit

    p = make_patient(phone=PHONE, first_name="Zoraida")
    a = _drafted(db, p)
    _approved(db, on_meta, a)
    outreach.send_action(db, a.id, NOON)
    _hook(client, "messages", _msg("STOP"))
    said = [e.summary for e in db.scalars(select(audit.AuditEvent).where(audit.AuditEvent.patient_id == p.id))]
    assert said and not any("Zoraida" in s for s in said)


def test_a_message_written_before_there_is_a_number_waits_for_it(client, db, tenant, app_saved, graph, make_patient):  # noqa: F811
    base = f"/api/admin/clinics/{tenant.id}/templates"
    t = _template(db, tenant)
    page = next(c for c in client.get(base).json()["criteria"] if c["purpose"] == "reactivation")
    opened = client.get(f"{base}/criteria/{page['id']}").json()
    assert opened["whatsapp"] is False and [m["id"] for m in opened["messages"] if m["channel"] == "whatsapp"] == [str(t.id)]
    r = client.post(f"{base}/{t.id}/approve").json()
    assert (r["wa_status"], r["wa_waits"]) == (None, True)  # test mode does not count it as approved by WhatsApp
    assert client.post(f"{base}/{t.id}/whatsapp").json()["wa_waits"] is True
    assert (t.status, t.wa_status, t.wa_sid) == ("approved", None, None)
    assert client.get(base).json()["whatsapp_stopped"] == []  # nothing for an admin to do
    t.reviewed_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db.flush()
    assert templates.refresh_whatsapp(db) == [] and t.wa_sid is None
    assert "whatsapp" not in _drafted(db, make_patient(phone=PHONE)).drafts

    assert _connect(client, tenant).status_code == 200
    assert [m["id"] for m in client.get(base).json()["whatsapp_stopped"]] == [str(t.id)]
    templates.refresh_whatsapp(db)
    assert t.wa_status == "pending" and t.wa_account == f"meta:{WABA}"
    asked = [b for m, p, _, b, _ in graph.calls if m == "POST" and p.endswith("message_templates")]
    assert len(asked) == 1
    templates.refresh_whatsapp(db)
    assert len([1 for m, p, *_ in graph.calls if m == "POST" and p.endswith("message_templates")]) == 1  # asked once
