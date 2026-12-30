"""What happens when Meta or Twilio does not answer, when the access token ends, and what Meta files a message under."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
import requests
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.modules import actions, outreach, templates, whatsapp_connect, whatsapp_send
from app.modules.outreach import Message
from app.modules.timeline.service import timeline
from app.modules.whatsapp_connect import WhatsAppAccount
from app.modules.whatsapp_connect.meta import GraphClient, MockClient, set_client
from app.modules.whatsapp_send import meta
from tests.test_whatsapp import (  # noqa: F401
    NOON,
    PHONE,
    SENDER,
    _approved,
    _drafted,
    _template,
    client,
    twilio,
)
from tests.test_whatsapp_connect import _connect as _sign_in
from tests.test_whatsapp_connect import client_for, mock_mode, owner  # noqa: F401
from tests.test_whatsapp_meta import SENDER_ID, _hook, _msg, app_saved, graph, on_meta, wording  # noqa: F401
from tests.test_whatsapp_meta import _connect as _admin_keys


@pytest.fixture
def outage(monkeypatch, graph):  # noqa: F811
    """Meta takes the message request and then: raises, or answers `reply`. Everything else works."""
    state = {"error": None, "reply": None}
    real = graph.request

    def request(method, url, **kw):
        if url.endswith("/messages") and (state["error"] or state["reply"]):
            graph.calls.append((method, url.split("/", 4)[-1], {}, kw["json"], ""))
            if state["error"]:
                raise state["error"]
            return state["reply"]
        return real(method, url, **kw)

    monkeypatch.setattr(meta.httpx, "request", request)
    return state


def _card(db, tenant, patient):
    a = _drafted(db, patient)
    _approved(db, tenant, a)
    return a


def _message(db, a):
    m = db.scalar(select(Message).where(Message.action_id == a.id, Message.direction == "out"))
    db.refresh(m)
    return m


# ---------- no clear answer ----------

@pytest.mark.parametrize("error,reply", [
    (httpx.ReadTimeout("x"), None), (httpx.WriteTimeout("x"), None), (httpx.RemoteProtocolError("x"), None), (httpx.ReadError("x"), None),
    (None, httpx.Response(504, text="<html>Gateway Timeout")), (None, httpx.Response(200, text="<html>")), (None, httpx.Response(200, json={}))])
def test_a_message_without_a_clear_answer_is_never_sent_again(db, on_meta, wording, graph, outage, make_patient, error, reply):  # noqa: F811
    p = make_patient(phone=PHONE)
    a = _card(db, on_meta, p)
    outage.update(error=error, reply=reply)
    assert outreach.send_action(db, a.id, NOON) == "unconfirmed"
    m = _message(db, a)
    assert (m.status, m.provider_message_id, a.status, a.block_reason) == ("unconfirmed", None, "sent", "not_confirmed")
    outage.update(error=None, reply=None)
    assert outreach.send_action(db, a.id, NOON) == "noop"  # the queue delivers the task again
    assert len(graph.sent()) == 1
    # Staff see it, it counts toward the weekly limit, and the card is not offered again.
    assert any(e["type"] == "not_confirmed" and e["channel"] == "whatsapp" for e in timeline(db, p)["events"])
    assert outreach.messaged_recently(db, on_meta, [p.id], datetime.now(timezone.utc)) == {p.id}


@pytest.mark.parametrize("error,reply", [
    (httpx.ConnectError("x"), None), (httpx.ConnectTimeout("x"), None),
    (None, httpx.Response(429, json={"error": {"code": 130429, "message": "rate"}})),
    (None, httpx.Response(503, json={"error": {"code": 131016, "message": "unavailable"}}))])
def test_a_message_that_surely_did_not_leave_is_tried_again(db, on_meta, wording, graph, outage, make_patient, error, reply):  # noqa: F811
    a = _card(db, on_meta, make_patient(phone=PHONE))
    outage.update(error=error, reply=reply)
    with pytest.raises(ProviderError):
        outreach.send_action(db, a.id, NOON)
    assert _message(db, a).status == "queued" and a.status == "approved"
    outage.update(error=None, reply=None)
    assert outreach.send_action(db, a.id, NOON) == "sent" and _message(db, a).status == "sent"


def test_a_worker_that_died_while_sending_does_not_send_twice(db, on_meta, wording, graph, make_patient, monkeypatch):  # noqa: F811
    a = _card(db, on_meta, make_patient(phone=PHONE))
    real = meta.MetaGateway.send
    monkeypatch.setattr(meta.MetaGateway, "send", lambda *x, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        outreach.send_action(db, a.id, NOON)
    monkeypatch.setattr(meta.MetaGateway, "send", real)
    m = _message(db, a)
    assert m.status == "sending"
    with pytest.raises(ProviderError):  # perhaps another worker is at it this second: look again later
        outreach.send_action(db, a.id, NOON)
    m.updated_at = datetime.now(timezone.utc) - timedelta(minutes=2)
    db.flush()
    assert outreach.send_action(db, a.id, NOON) == "unconfirmed" and graph.sent() == []


@pytest.mark.parametrize("status,reason", [("delivered", None), ("failed", None)])
def test_a_later_receipt_settles_it(client, db, on_meta, wording, graph, outage, make_patient, status, reason):  # noqa: F811
    a = _card(db, on_meta, make_patient(phone=PHONE))
    outage["error"] = httpx.ReadTimeout("x")
    outreach.send_action(db, a.id, NOON)
    m = _message(db, a)
    assert graph.sent()[0]["biz_opaque_callback_data"] == str(m.id)
    receipt = {"metadata": {"phone_number_id": SENDER_ID}, "statuses": [
        {"id": "wamid.late", "status": status, "biz_opaque_callback_data": str(m.id)}]}
    assert _hook(client, "messages", receipt).status_code == 200
    m = _message(db, a)
    db.refresh(a)
    assert (m.status, m.provider_message_id, a.block_reason) == (status, "wamid.late", None)
    # An id of ours in a receipt for another message changes nothing any more.
    receipt["statuses"][0] |= {"id": "wamid.other", "status": "failed"}
    _hook(client, "messages", receipt)
    assert _message(db, a).status == status
    receipt["statuses"][0]["biz_opaque_callback_data"] = "not-an-id"
    assert _hook(client, "messages", receipt).status_code == 200


def test_staff_answer_without_a_clear_answer_is_kept(client, db, on_meta, graph, outage, make_patient, monkeypatch):  # noqa: F811
    p = make_patient(phone=PHONE)
    _hook(client, "messages", _msg())
    monkeypatch.setattr(outreach.service, "_quiet_until", lambda *a: None)
    outage["error"] = httpx.ReadTimeout("x")
    r = client.post(f"/api/conversations/{p.id}/send", json={"text": "Tuesday works", "channel": "whatsapp"})
    assert r.status_code == 200 and r.json()["status"] == "unconfirmed"
    assert client.get(f"/api/conversations/{p.id}").json()["messages"][-1]["status"] == "unconfirmed"
    assert client.get("/api/conversations").json()[0]["state_label"] == "Not confirmed"
    outage["error"] = httpx.ConnectError("x")  # nothing went out: say so, as before
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "Tuesday", "channel": "whatsapp"}).status_code >= 400


@pytest.mark.parametrize("error,unconfirmed", [
    (requests.exceptions.ReadTimeout("x"), True), (requests.exceptions.ConnectionError("Connection aborted"), True),
    (requests.exceptions.ConnectTimeout("x"), False)])
def test_twilio_without_an_answer(monkeypatch, error, unconfirmed):
    from types import SimpleNamespace

    from app.modules.outreach import providers

    def create(**kw):
        raise error

    monkeypatch.setattr("twilio.rest.Client", lambda *a, **k: SimpleNamespace(messages=SimpleNamespace(create=create)))
    for provider in (providers.TwilioSms(), whatsapp_send.twilio._Messages()):
        with pytest.raises(ProviderError) as e:
            provider._create(to=PHONE, from_=SENDER, body="x")
        assert e.value.unconfirmed is unconfirmed and e.value.permanent is unconfirmed


@pytest.mark.parametrize("status,code,unconfirmed", [(500, 20500, True), (504, None, True), (503, 20503, False), (429, 20429, False), (400, 21211, False)])
def test_twilio_errors(monkeypatch, status, code, unconfirmed):
    from types import SimpleNamespace

    from twilio.base.exceptions import TwilioRestException

    from app.modules.outreach import providers

    def create(**kw):
        raise TwilioRestException(status, "/Messages", code=code)

    monkeypatch.setattr("twilio.rest.Client", lambda *a, **k: SimpleNamespace(messages=SimpleNamespace(create=create)))
    with pytest.raises(ProviderError) as e:
        providers.TwilioSms().send(PHONE, "x", SENDER)
    assert e.value.unconfirmed is unconfirmed


# ---------- the access token ----------

def _account(db, tenant):
    a = whatsapp_connect.live(db, tenant.id)
    db.refresh(a)
    return a


def test_error_190_asks_to_reconnect_and_stops_sending(client, db, tenant, on_meta, wording, graph, make_patient):  # noqa: F811
    a, b = _card(db, on_meta, make_patient(phone=PHONE)), _card(db, on_meta, make_patient(phone="+32470123457"))
    graph.fail = 190
    assert outreach.send_action(db, a.id, NOON) == "blocked:whatsapp_needs_reconnect"
    row = _account(db, on_meta)
    assert (row.status, row.last_error) == ("needs_reconnect", "invalid_token")
    assert "access token" in whatsapp_send.problem(db, on_meta)
    n = len(graph.sent())
    assert outreach.send_action(db, b.id, NOON) == "blocked:whatsapp_needs_reconnect" and len(graph.sent()) == n  # not even tried
    assert a.status == b.status == "awaiting_approval"  # both wait on Today
    graph.fail = None
    assert _admin_keys(client, tenant, token="EAAnew").status_code == 200
    actions.approve(db, on_meta.id, b.id, "o@example.com")
    assert outreach.send_action(db, b.id, NOON) == "sent"


def test_error_190_on_a_staff_answer_or_a_template_counts_too(client, db, on_meta, graph, make_patient, monkeypatch):  # noqa: F811
    p = make_patient(phone=PHONE)
    _hook(client, "messages", _msg())
    monkeypatch.setattr(outreach.service, "_quiet_until", lambda *a: None)
    graph.fail = 190
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "Yes", "channel": "whatsapp"}).status_code >= 400
    assert _account(db, on_meta).status == "needs_reconnect"
    _account(db, on_meta).status = "connected"
    t = _template(db, on_meta)
    templates.approve(db, on_meta.id, t.id, "admin@example.com")
    templates.register_whatsapp(db, on_meta.id, t.id)
    assert t.wa_status == "error" and _account(db, on_meta).status == "needs_reconnect"


def test_an_old_token_does_not_disconnect_the_new_one(db, on_meta):  # noqa: F811
    row = _account(db, on_meta)
    assert whatsapp_connect.token_refused(db, row.id, "an earlier token") is False and row.status == "connected"
    assert whatsapp_connect.token_refused(db, row.id, row.token_enc) is True and row.status == "needs_reconnect"


def test_connect_saves_when_the_token_ends_and_shows_it(db, tenant, owner):  # noqa: F811
    ends = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=60)

    class Meta(MockClient):
        def token_expires_at(self, token):
            return ends

    set_client(Meta())
    assert _sign_in(owner).json()["state"] == "connected"
    row = db.scalar(select(WhatsAppAccount))
    assert row.token_expires_at == ends and owner.get("/api/whatsapp/connect").json()["reconnect_by"] is None
    assert _sign_in(owner).status_code == 409  # far from the end: nothing to renew
    row.token_expires_at = datetime.now(timezone.utc) + timedelta(days=5)
    db.flush()
    assert owner.get("/api/whatsapp/connect").json()["reconnect_by"]
    card = next(c for c in owner.get("/api/connections").json()["channels"] if c["key"] == "whatsapp")
    assert card["reconnect_by"] and not card["healthy"]
    assert _sign_in(owner).json()["state"] == "connected"  # renewed before messages stop
    db.refresh(row)
    assert row.token_expires_at == ends
    row.token_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.flush()
    view = owner.get("/api/whatsapp/connect").json()
    assert (view["state"], view["error"]) == ("needs_reconnect", "invalid_token")
    assert whatsapp_send.needs_reconnect(db, tenant)
    assert _sign_in(owner).json()["state"] == "connected" and not whatsapp_send.needs_reconnect(db, tenant)


def test_the_real_client_reads_the_end_of_the_token_once(monkeypatch):
    asked, ends = [], 1_800_000_000

    def request(method, url, **kw):
        asked.append(url)
        return httpx.Response(200, json={"data": {"is_valid": True, "expires_at": ends, "granular_scopes": [
            {"scope": "whatsapp_business_messaging", "target_ids": ["5"]}]}})

    monkeypatch.setattr(httpx, "request", request)
    api = GraphClient()
    assert api.wabas_of_token("t") == {"5"} and api.token_expires_at("t") == datetime.fromtimestamp(ends, timezone.utc)
    assert asked == [f"https://graph.facebook.com/{get_settings().meta_graph_version}/debug_token"]
    ends = 0
    assert GraphClient().token_expires_at("t") is None  # it does not end


# ---------- the category ----------

def test_the_category_fits_the_message_and_follows_meta(db, on_meta, graph, make_patient):  # noqa: F811
    texts = {"reactivation": "Hi {first_name}, we would love to see you at {clinic_name}. Reply and we will find a time.",
             "thanks": "Hi {first_name}, thank you for your visit to {clinic_name}. If you have any question, reply to this message."}
    made = {}
    for purpose, body in texts.items():
        t = made[purpose] = templates.service.create(db, on_meta.id, purpose=purpose, channel="whatsapp", language="en", level=5,
                                                     key=templates.segments.UNIVERSAL, subject=None, body=body, by="admin@example.com")
        templates.approve(db, on_meta.id, t.id, "admin@example.com")
        templates.register_whatsapp(db, on_meta.id, t.id)
    asked = {b["name"].split("_")[0]: b["category"] for m, p, _, b, _ in graph.calls if m == "POST" and p.endswith("message_templates")}
    assert asked == {"reactivation": "MARKETING", "thanks": "UTILITY"}
    assert (made["reactivation"].wa_category, made["thanks"].wa_category) == ("marketing", "utility")
    real = graph.answer

    def answer(method, path, params, body):  # Meta files it as marketing after all
        code, out = real(method, path, params, body)
        if path.endswith("message_templates") and method == "GET":
            out = {"data": [t | {"category": "MARKETING"} for t in out["data"]]}
        return code, out

    graph.answer = answer
    graph.approve_all()
    templates.register_whatsapp(db, on_meta.id, made["thanks"].id)
    assert (made["thanks"].wa_status, made["thanks"].wa_category) == ("approved", "marketing")
    templates.register_whatsapp(db, on_meta.id, made["reactivation"].id)
    made["reactivation"].wa_category = "utility"
    a = _card(db, on_meta, make_patient(phone=PHONE))
    assert outreach.send_action(db, a.id, NOON) == "sent" and _message(db, a).wa_category == "utility"  # what the cost is worked out from
