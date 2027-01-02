"""A number that stays in the WhatsApp Business app: never registered, each sync sent once, nothing old kept."""
# ruff: noqa: F811 (pytest fixtures shared with the other WhatsApp tests)

import json
import logging
import time
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.modules import actions, outreach, patients
from app.modules.outreach import Message
from app.modules.whatsapp_connect import coexistence as coex
from app.modules.whatsapp_connect import meta, service
from app.modules.whatsapp_connect.meta import GraphClient, MetaError, MockClient
from app.modules.whatsapp_connect.models import WhatsAppAccount
from tests.test_whatsapp import PHONE, client  # noqa: F401
from tests.test_whatsapp_connect import (  # noqa: F401
    _connect,
    _event,
    _post,
    client_for,
    mock_mode,
    owner,
)
from tests.test_whatsapp_meta import (  # noqa: F401
    NUMBER,
    SENDER_ID,
    _hook,
    app_saved,
    graph,
    on_meta,
)
from tests.test_whatsapp_meta import _connect as _admin_connect
from tests.test_whatsapp_routing import _check

APP = Path(__file__).resolve().parents[1] / "app"


class Spy(MockClient):
    """The mock, writing down what would change something at Meta."""

    def __init__(self):
        self.calls = []

    def register(self, token, phone_number_id, pin):
        self.calls.append("register")

    def request_sync(self, token, phone_number_id, sync_type):
        self.calls.append(sync_type)
        super().request_sync(token, phone_number_id, sync_type)


@pytest.fixture
def offered(mock_mode, monkeypatch):
    monkeypatch.setattr(mock_mode, "whatsapp_coexistence", True)
    spy = Spy()
    meta.set_client(spy)
    return spy


def _row(db) -> WhatsAppAccount:
    row = db.scalars(select(WhatsAppAccount).where(WhatsAppAccount.status != "disconnected")).one()
    db.refresh(row)
    return row


def _join(c, code="mock-coex", **kw):
    r = _connect(c, code=code, coexistence=True, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def _states(db):
    row = _row(db)
    return row.contacts_sync_state, row.history_sync_state


def _age(db, **delta):
    """Move what happened into the past."""
    row = _row(db)
    for field in ("onboarded_at", "contacts_sync_at", "history_sync_at"):
        if getattr(row, field) is not None:
            setattr(row, field, getattr(row, field) - timedelta(**delta))
    db.commit()


SYNCS = ["smb_app_state_sync", "history"]


# ---------- the setting ----------


def test_it_is_off_unless_the_site_turns_it_on():
    assert Settings.model_fields["whatsapp_coexistence"].default is False


def test_when_off_the_screen_offers_nothing_and_the_api_refuses(db, owner):
    assert owner.get("/api/whatsapp/connect/config").json()["coexistence"] is False
    for code in ("mock-coex", "mock-ok"):
        r = _connect(owner, code=code, coexistence=True)
        assert r.status_code == 400 and r.json()["detail"] == service.NOT_OFFERED
    assert db.scalar(select(func.count()).select_from(WhatsAppAccount)) == 0


def test_a_number_on_the_app_is_not_taken_as_an_ordinary_one(db, owner, offered):
    r = _connect(owner, code="mock-coex", coexistence=False)
    assert r.status_code == 400 and r.json()["detail"] == service.CHOOSE_APP
    assert offered.calls == [] and db.scalar(select(func.count()).select_from(WhatsAppAccount)) == 0


def test_with_it_off_a_number_on_the_app_is_still_never_registered(db, owner, mock_mode):
    spy = Spy()
    spy.unsubscribe = lambda *a, **k: spy.calls.append("unsubscribe")
    meta.set_client(spy)
    v = _connect(owner, code="mock-coex").json()
    assert v["state"] == "needs_attention" and v["error"] == "on_business_app"
    assert spy.calls == ["unsubscribe"] and _row(db).webhook_subscribed_at is None


def _asked(spy, fail=False):
    """Count the is_on_biz_app calls, or make them fail."""

    def app_status(token, phone_number_id):
        spy.calls.append("asked")
        if fail:
            raise MetaError("failed", temporary=True)
        return False, "CLOUD_API"

    spy.app_status = app_status


@pytest.mark.parametrize("on, asked", [(False, 1), (True, 2)])
def test_how_often_an_ordinary_connect_asks(db, owner, mock_mode, monkeypatch, on, asked):
    monkeypatch.setattr(mock_mode, "whatsapp_coexistence", on)
    spy = Spy()
    _asked(spy)
    meta.set_client(spy)
    assert _connect(owner).json()["state"] == "connected"
    assert spy.calls.count("asked") == asked and spy.calls[-1] == "register"


def test_with_it_off_a_failed_question_stops_only_the_registration(db, owner, mock_mode):
    spy = Spy()
    _asked(spy, fail=True)
    meta.set_client(spy)
    v = _connect(owner).json()
    assert v["state"] == "needs_attention" and v["error"] == "register_failed" and "register" not in spy.calls
    _asked(spy)
    assert owner.post("/api/whatsapp/connect/retry", json={}).json()["state"] == "connected"


def test_with_it_on_a_failed_question_saves_nothing(db, owner, offered):
    _asked(offered, fail=True)
    assert _connect(owner).status_code == 502
    assert db.scalar(select(func.count()).select_from(WhatsAppAccount)) == 0


def test_a_number_meta_does_not_put_on_the_app_is_not_taken_as_one(db, owner, offered):
    r = _connect(owner, code="mock-ok", coexistence=True)
    assert r.status_code == 502 and r.json()["detail"] == service.APP_NOT_CONFIRMED
    assert offered.calls == []


def test_a_number_that_is_not_on_the_app_is_registered_as_before(db, owner, offered):
    assert _connect(owner).json()["state"] == "connected"
    row = _row(db)
    assert offered.calls == ["register"] and not row.coexistence and row.onboarded_at is None
    assert coex.run_syncs(db) == 0


def test_a_retry_asks_meta_again_before_it_registers(db, owner, offered):
    assert _connect(owner, code="mock-subscribe-fails").json()["state"] == "needs_attention"
    offered.app_status = lambda token, phone_number_id: (True, "CLOUD_API")  # it is on the app by now
    v = owner.post("/api/whatsapp/connect/retry", json={"pin": "123456"}).json()
    assert v["state"] == "needs_attention" and v["error"] == "on_business_app" and offered.calls == []


def test_the_numbers_id_may_be_left_out_of_metas_answer(db, owner, offered):
    r = owner.post("/api/whatsapp/connect", json={"code": "mock-coex", "waba_id": "mock-waba-1", "coexistence": True})
    assert r.status_code == 200 and r.json()["phone_number_id"] == "mock-phone-1"
    assert owner.post("/api/whatsapp/connect", json={"code": "mock-ok", "waba_id": "mock-waba-1"}).status_code == 422


# ---------- the two syncs ----------


def test_each_sync_is_sent_once_and_the_number_is_never_registered(db, owner, offered):
    v = _join(owner)
    assert v["state"] == "connected" and v["sync"]["contacts"] == v["sync"]["history"] == "pending"
    assert coex.run_syncs(db) == 2
    assert coex.run_syncs(db) == 0
    assert owner.post("/api/whatsapp/connect/retry", json={"pin": "123456"}).status_code == 200
    _age(db, hours=1)
    assert coex.run_syncs(db) == 0
    assert offered.calls == SYNCS and _states(db) == ("requested", "requested")
    row = _row(db)
    assert row.registered_at is None and row.pin_enc is None


def test_a_refused_sync_is_tried_again_a_few_minutes_later(db, owner, offered):
    _join(owner, code="mock-coex-sync-fails")
    assert coex.run_syncs(db) == 2 and _states(db) == ("failed", "failed")
    assert coex.run_syncs(db) == 0  # not at once
    _age(db, minutes=5)
    assert coex.run_syncs(db) == 2 and _states(db) == ("requested", "requested")
    assert coex.run_syncs(db) == 0


def test_a_sync_without_an_answer_is_never_sent_again(db, owner, offered):
    _join(owner, code="mock-coex-sync-timeout")
    assert coex.run_syncs(db) == 2 and _states(db) == ("unconfirmed", "unconfirmed")
    _age(db, hours=2)
    assert coex.run_syncs(db) == 0 and offered.calls == SYNCS


def test_a_run_that_stopped_while_sending_is_not_repeated(db, owner, offered):
    _join(owner)
    row = _row(db)
    row.contacts_sync_state, row.contacts_sync_at = "sending", row.onboarded_at
    row.history_sync_state = "requested"
    db.commit()
    assert coex.run_syncs(db) == 0 and _states(db) == ("sending", "requested")  # it may still be under way
    _age(db, minutes=11)
    assert coex.run_syncs(db) == 0 and _states(db) == ("unconfirmed", "requested") and offered.calls == []


def test_after_24_hours_nothing_more_is_sent(db, owner, offered):
    _join(owner, code="mock-coex-sync-down")
    assert coex.run_syncs(db) == 2
    _age(db, hours=25)
    assert owner.get("/api/whatsapp/connect").json()["sync"]["history"] == "expired"
    assert coex.run_syncs(db) == 0 and _states(db) == ("expired", "expired") and offered.calls == SYNCS


def test_no_sync_before_messages_are_confirmed_to_come_here(db, owner, offered):
    _join(owner)
    row = _row(db)
    row.webhook_subscribed_at = None
    db.commit()
    assert coex.run_syncs(db) == 0 and offered.calls == [] and _states(db) == ("pending", "pending")


def test_no_sync_after_a_disconnect(db, owner, offered):
    _join(owner)
    assert owner.post("/api/whatsapp/connect/disconnect").status_code == 200
    assert coex.run_syncs(db) == 0 and offered.calls == []


def test_a_disconnect_on_the_phone_and_a_new_sign_in_start_the_syncs_again(db, owner, offered):
    _join(owner)
    coex.run_syncs(db)
    assert _post(owner, _event()).status_code == 200  # PARTNER_REMOVED
    assert owner.get("/api/whatsapp/connect").json()["state"] == "needs_reconnect"
    v = _join(owner)
    assert v["state"] == "connected" and v["sync"]["contacts"] == "pending"
    assert coex.run_syncs(db) == 2


def test_renewing_the_sign_in_does_not_repeat_the_syncs(db, owner, offered):
    _join(owner)
    coex.run_syncs(db)
    row = _row(db)
    row.status, row.last_error = "needs_reconnect", "invalid_token"
    db.commit()
    assert _join(owner)["state"] == "connected" and coex.run_syncs(db) == 0


@pytest.mark.parametrize(
    "answer, unclear",
    [
        (httpx.ReadTimeout("slow"), True),
        (httpx.ConnectError("down"), False),
        (httpx.Response(400, json={"error": {"code": 100}}), False),
        (httpx.Response(502, json={}), True),
        (httpx.Response(200, json={}), True),
    ],
)
def test_only_a_clear_refusal_counts_as_not_sent(monkeypatch, answer, unclear):
    def request(method, url, **kw):
        assert (method, url.rsplit("/", 2)[-2:]) == ("POST", ["555", "smb_app_data"])
        assert kw["json"] == {"messaging_product": "whatsapp", "sync_type": "history"}
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(meta.httpx, "request", request)
    with pytest.raises(MetaError) as caught:
        GraphClient().request_sync("t", "555", "history")
    assert caught.value.unclear is unclear


# ---------- nothing old is kept ----------

PRIVATE = "Zephyrine-private-note"


def _history(errors=None):
    row = {"errors": errors} if errors else {
        "metadata": {"phase": 0, "chunk_order": 1, "progress": 100},
        "threads": [{"id": PHONE[1:], "messages": [
            {"from": PHONE[1:], "id": "wamid.old1", "timestamp": "1700000000", "type": "text", "text": {"body": "STOP"}},
            {"from": PHONE[1:], "id": "wamid.old2", "timestamp": "1700000001", "type": "text", "text": {"body": "START"}},
            {"from": NUMBER[1:], "to": PHONE[1:], "id": "wamid.old3", "timestamp": "1700000002", "type": "text",
             "text": {"body": PRIVATE}}]}]}
    return {"metadata": {"phone_number_id": SENDER_ID}, "history": [row]}


CONTACTS = {"metadata": {"phone_number_id": SENDER_ID}, "state_sync": [
    {"type": "contact", "action": "add", "contact": {"full_name": PRIVATE, "phone_number": PHONE[1:]}}]}


@pytest.mark.parametrize("opted_in", [True, False])
def test_what_a_sync_brings_changes_nothing(client, db, on_meta, make_patient, caplog, opted_in):  # noqa: F811
    p = make_patient(phone=PHONE)
    patients.mark_whatsapp(db, p.id, opted_in=opted_in)
    db.commit()

    def snapshot():
        db.refresh(p)
        counts = [db.scalar(select(func.count()).select_from(t)) for t in (Message, actions.Action, patients.OptOut,
                                                                          patients.ConsentEvent, patients.Patient)]
        return counts, p.whatsapp_opt_in, p.whatsapp_opted_out_at

    before = snapshot()
    with caplog.at_level(logging.DEBUG):
        assert _hook(client, "history", _history()).status_code == 200
        assert _hook(client, "smb_app_state_sync", CONTACTS).status_code == 200
    assert snapshot() == before
    assert PRIVATE not in caplog.text and PHONE[1:] not in caplog.text


def test_a_clinic_that_does_not_share_its_chats_is_shown_so(db, owner, offered):
    _join(owner)
    coex.run_syncs(db)
    value = _history([{"code": coex.DECLINED_CODE}])
    value["metadata"]["phone_number_id"] = "mock-phone-1"
    raw = json.dumps({"object": "whatsapp_business_account", "entry": [
        {"id": "mock-waba-1", "changes": [{"field": "history", "value": value}]}]}).encode()
    assert _post(owner, raw).status_code == 200
    assert _states(db) == ("requested", "declined")


def _echo(**message):
    return {"metadata": {"phone_number_id": SENDER_ID}, "message_echoes": [
        {"from": NUMBER[1:], "to": PHONE[1:], "timestamp": str(int(time.time())), **message}]}


def test_a_message_deleted_on_the_phone_is_deleted_here_too(client, db, on_meta, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    _hook(client, "smb_message_echoes", _echo(id="wamid.e1", type="text", text={"body": PRIVATE}))
    copy = db.scalar(select(Message).where(Message.patient_id == p.id))
    assert copy.body == PRIVATE
    _hook(client, "smb_message_echoes", _echo(id="wamid.r1", type="revoke", revoke={"original_message_id": "wamid.e1"}))
    db.refresh(copy)
    assert copy.body == outreach.service.DELETED_ON_PHONE
    assert db.scalar(select(func.count()).select_from(Message)) == 1


# ---------- the admin panel, and the regular check ----------


def _at_meta(graph):  # noqa: F811
    return [p for m, p, *_ in graph.calls if m != "GET" and p.startswith(SENDER_ID)]


@pytest.mark.parametrize("on, pin", [(False, "123456"), (True, "123456")])
def test_admin_keys_never_register_a_number_on_the_app(client, db, tenant, graph, app_saved, monkeypatch, on, pin):  # noqa: F811
    monkeypatch.setattr(service.get_settings(), "whatsapp_coexistence", on)
    graph.on_app = True
    assert _admin_connect(client, tenant, pin=pin).status_code == 409
    assert _at_meta(graph) == [] and graph.override is None and not graph.subscribed
    assert db.scalar(select(func.count()).select_from(WhatsAppAccount)) == 0


def test_with_it_off_admin_keys_without_a_pin_do_not_ask(client, db, tenant, graph, app_saved):  # noqa: F811
    graph.on_app = True
    assert _admin_connect(client, tenant).status_code == 200
    assert not [p for _, path, p, *_ in graph.calls if path == SENDER_ID and "is_on_biz_app" in str(p.get("fields"))]
    assert _at_meta(graph) == [] and not _row(db).coexistence


def test_admin_keys_save_a_number_on_the_app_without_registering_it(client, db, tenant, graph, app_saved, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service.get_settings(), "whatsapp_coexistence", True)
    graph.on_app = True
    assert _admin_connect(client, tenant).status_code == 200
    row = _row(db)
    assert row.coexistence and row.registered_at is None and row.onboarded_at is None and _at_meta(graph) == []
    monkeypatch.setattr(service.get_settings(), "whatsapp_coexistence", False)
    assert _admin_connect(client, tenant).status_code == 200  # saving a connected number again still works


def test_the_check_learns_of_a_disconnect_on_the_phone(client, db, tenant, graph, app_saved, monkeypatch):  # noqa: F811
    monkeypatch.setattr(service.get_settings(), "whatsapp_coexistence", True)
    graph.on_app = True
    assert _admin_connect(client, tenant).status_code == 200
    assert _check(db).status == "connected"
    graph.on_app = False
    before = len(graph.calls)
    row = _check(db)
    assert (row.status, row.last_error) == ("needs_reconnect", "access_removed")
    assert all(m == "GET" for m, *_ in graph.calls[before:])  # nothing is subscribed again, or registered


def test_nothing_ever_deregisters_a_number():
    for f in APP.rglob("*.py"):
        assert "/deregister" not in f.read_text(), f.name
