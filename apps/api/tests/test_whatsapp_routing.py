"""Two sites, one Meta app: each site must receive its own clinics' messages, or not count as connected.

Also what a site learns without webhooks (templates and account events go to the app's one callback URL), and the
marketing opt-out that comes back with a refused message.
"""

import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.modules import outreach, patients, templates
from app.modules.outreach import Message
from app.modules.whatsapp_connect import WhatsAppAccount, routing
from app.modules.whatsapp_connect import meta as connect_meta
from app.modules.whatsapp_send import meta, service
from app.modules.whatsapp_send.models import WhatsAppProvider
from tests.test_whatsapp import NOON, PHONE, _approved, _drafted, client  # noqa: F401
from tests.test_whatsapp_meta import (  # noqa: F401
    APP,
    APP_URL,
    HOOK,
    NUMBER,
    SECRET,
    SENDER_ID,
    TOKEN,
    WABA,
    _connect,
    _hook,
    _msg,
    app_saved,
    graph,
    on_meta,
    wording,
)


def _row(db):
    return db.scalar(select(WhatsAppAccount).where(WhatsAppAccount.status != "disconnected"))


def _writes(graph):  # noqa: F811
    return [(m, p) for m, p, *_ in graph.calls if m != "GET" and p.endswith("subscribed_apps")]


def _blocked(db, tenant, patient):
    db.refresh(patient)
    return outreach.check_eligibility(db, tenant, patient, "whatsapp", NOON)


def _check(db):
    row = _row(db)
    row.checked_at = None
    db.commit()
    service.check_connections(db)
    db.refresh(row)
    return row


# ---------- the admin panel ----------


def test_admin_connect_points_the_account_at_this_site(db, on_meta, graph):  # noqa: F811
    assert graph.override == HOOK and graph.subscribed
    sent = next(b for m, p, _, b, _ in graph.calls if p.endswith("subscribed_apps") and b)
    assert sent == {"override_callback_uri": HOOK, "verify_token": service.meta_keys(db)[2]}
    assert _row(db).webhook_subscribed_at is not None


@pytest.mark.parametrize("failure", ["override_fails", "override_ignored"])
def test_admin_never_connects_without_a_confirmed_override(client, db, tenant, graph, app_saved, failure):  # noqa: F811
    setattr(graph, failure, True)
    r = _connect(client, tenant)
    assert r.status_code == 409 and "did not confirm" in r.json()["detail"]
    assert _row(db) is None and db.get(WhatsAppProvider, tenant.id) is None and not tenant.whatsapp_from_number
    assert not graph.subscribed, "a subscription without an override sends messages to the other site"


def test_admin_connect_fails_when_the_number_has_another_override(client, db, tenant, graph, app_saved):  # noqa: F811
    graph.phone_override = "https://elsewhere.example.test/hook"
    assert _connect(client, tenant).status_code == 409 and _row(db) is None


def test_admin_connect_needs_an_https_address(client, tenant, graph, app_saved, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "public_base_url", "http://localhost:8000")
    assert _connect(client, tenant).status_code == 409 and not _writes(graph)


def test_saving_again_shows_a_lost_override_and_stops_sending(client, db, on_meta, graph, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    assert _blocked(db, on_meta, p) is None
    graph.override, graph.override_fails = None, True
    assert _connect(client, on_meta).status_code == 409
    row = _row(db)
    assert (row.status, row.last_error, row.webhook_subscribed_at) == ("needs_attention", "webhook_failed", None)
    assert _blocked(db, on_meta, p) == "whatsapp_not_connected"
    assert "did not confirm" in client.get("/api/admin/whatsapp").text
    graph.override_fails = False
    assert _connect(client, on_meta).status_code == 200 and _blocked(db, on_meta, p) is None


def test_admin_registers_and_asks_meta_whether_the_number_may_send(client, db, tenant, graph, app_saved):  # noqa: F811
    graph.health = "BLOCKED"
    assert "cannot send" in _connect(client, tenant).json()["detail"] and _row(db) is None
    graph.health = "AVAILABLE"
    assert _connect(client, tenant, pin="482913").status_code == 200
    assert any(p == f"{SENDER_ID}/register" and b["pin"] == "482913" for _, p, _, b, _ in graph.calls)
    assert "482913" not in (_row(db).pin_enc or "")


# ---------- Connect WhatsApp ----------


@pytest.fixture
def meta_mode(monkeypatch, graph):  # noqa: F811
    """Connect WhatsApp against the real Graph client."""
    s = get_settings()
    for key, value in {"whatsapp_connect_mode": "meta", "meta_app_id": APP, "meta_app_secret": SECRET,
                       "meta_es_config_id": "cfg", "meta_webhook_verify_token": "verify"}.items():
        monkeypatch.setattr(s, key, value)
    plain = graph.answer

    def answer(method, path, params, body):
        if path == "debug_token":
            scope = {"scope": "whatsapp_business_management", "target_ids": [int(WABA)]}
            return 200, {"data": {"is_valid": True, "expires_at": 0, "granular_scopes": [scope]}}
        if path == WABA:
            return 200, {}
        return plain(method, path, params, body)

    monkeypatch.setattr(graph, "answer", answer)
    monkeypatch.setattr(connect_meta.httpx, "get", lambda *a, **k: httpx.Response(200, json={"access_token": TOKEN}))
    connect_meta.set_client(None)


def _sign_in(c, **over):
    return c.post("/api/whatsapp/connect", json={"code": "c", "waba_id": WABA, "phone_number_id": SENDER_ID, **over})


@pytest.mark.parametrize("failure", ["override_fails", "override_ignored"])
def test_connect_is_never_connected_without_the_override(client, db, tenant, graph, meta_mode, failure):  # noqa: F811
    setattr(graph, failure, True)
    v = _sign_in(client).json()
    assert (v["state"], v["failed_step"]) == ("needs_attention", "subscribe")
    assert not graph.subscribed and db.get(WhatsAppProvider, tenant.id) is None
    assert _row(db).webhook_subscribed_at is None
    setattr(graph, failure, False)
    assert client.post("/api/whatsapp/connect/retry", json={}).json()["state"] == "connected"
    assert graph.override == HOOK


def test_connect_sends_the_app_secret_proof(client, graph, meta_mode):  # noqa: F811
    assert _sign_in(client).json()["state"] == "connected"
    want = hmac.new(SECRET.encode(), TOKEN.encode(), hashlib.sha256).hexdigest()
    with_token = [c for c in graph.calls if c[4] == f"Bearer {TOKEN}"]
    assert with_token and all(c[2].get("appsecret_proof") == want for c in with_token)


def test_keeping_the_business_app_is_not_offered_yet(client, db, graph, meta_mode):  # noqa: F811
    assert _sign_in(client, coexistence=True).status_code == 400 and _row(db) is None


def test_disconnect_leaves_the_other_sites_subscription(client, db, graph, meta_mode):  # noqa: F811
    _sign_in(client)
    graph.override = APP_URL  # the same account was connected on the other site since
    assert client.post("/api/whatsapp/connect/disconnect").status_code == 200
    assert graph.subscribed and graph.override == APP_URL


def test_withdraw_removes_the_subscription_when_the_route_cannot_be_read():
    done = []

    def call(method, path, params=None, body=None):
        if method == "GET":
            raise RuntimeError("no answer")
        done.append((method, path))
        return {}

    routing.withdraw(call, WABA, SENDER_ID, HOOK)
    assert done == [("DELETE", f"{WABA}/subscribed_apps")]


# ---------- events of the other site's clinics ----------


def test_events_for_accounts_this_site_does_not_have_are_ignored(client, db, on_meta, wording, make_patient):  # noqa: F811
    make_patient(phone=PHONE)
    name, language = wording.wa_sid.rsplit("/", 1)
    before = (_row(db).status, wording.wa_status, len(db.scalars(select(Message)).all()))
    for field, value in (
        ("message_template_status_update", {"event": "REJECTED", "message_template_name": name, "message_template_language": language}),
        ("account_update", {"event": "ACCOUNT_DELETED"}),
        ("account_update", {"event": "PARTNER_REMOVED", "waba_info": {"waba_id": "999000111"}}),
        ("messages", {**_msg("STOP"), "metadata": {"phone_number_id": "999000222"}}),
    ):
        assert _hook(client, field, value, waba="999000111").status_code == 200
    db.refresh(wording)
    assert (_row(db).status, wording.wa_status, len(db.scalars(select(Message)).all())) == before


def test_marketing_switch_webhooks_are_no_longer_read(client, db, on_meta, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    assert "user_preferences" not in meta.WEBHOOK_FIELDS
    choice = {"metadata": {"phone_number_id": SENDER_ID},
              "user_preferences": [{"wa_id": PHONE[1:], "category": "marketing_messages", "value": "stop", "timestamp": 1}]}
    assert _hook(client, "user_preferences", choice).status_code == 200
    assert _blocked(db, on_meta, p) is None


@pytest.mark.parametrize("status", ["PAUSED", "DISABLED", "REJECTED"])
def test_polling_learns_what_meta_did_to_a_template(db, wording, graph, status):  # noqa: F811
    graph.templates = dict.fromkeys(graph.templates, status)
    wording.wa_checked_at -= timedelta(hours=7)
    db.flush()
    templates.refresh_whatsapp(db)
    assert wording.wa_status == status.lower()


# ---------- the regular check ----------


def test_the_check_learns_restrictions_and_their_end(db, on_meta, graph):  # noqa: F811
    graph.health = "BLOCKED"
    assert (_check(db).status, _row(db).last_error) == ("needs_attention", "account_restricted")
    graph.health = "LIMITED"
    assert (_check(db).status, _row(db).quality) == ("connected", "YELLOW")


def test_the_check_learns_that_the_token_is_refused(db, on_meta, graph):  # noqa: F811
    graph.fail = 190
    assert (_check(db).status, _row(db).last_error) == ("needs_reconnect", "invalid_token")


def test_the_check_ignores_an_answer_it_cannot_act_on(db, on_meta, graph):  # noqa: F811
    graph.fail = 131000
    assert _check(db).status == "connected" and _row(db).webhook_subscribed_at is not None


def test_the_check_puts_back_a_missing_override(db, on_meta, graph):  # noqa: F811
    graph.override = None  # messages would go to the app's URL
    assert _check(db).status == "connected" and graph.override == HOOK


def test_the_check_removes_the_subscription_when_it_cannot_put_it_back(db, on_meta, graph, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    graph.override, graph.override_fails = None, True
    assert (_check(db).status, _row(db).last_error) == ("needs_attention", "webhook_failed")
    assert not graph.subscribed and _blocked(db, on_meta, p) == "whatsapp_not_connected"
    graph.override_fails = False
    assert _check(db).status == "connected" and graph.override == HOOK


def test_the_check_does_not_fight_the_other_site(db, on_meta, graph, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    graph.override, writes = APP_URL, len(_writes(graph))
    assert (_check(db).status, _row(db).last_error) == ("needs_attention", "webhook_elsewhere")
    assert len(_writes(graph)) == writes and _blocked(db, on_meta, p) == "whatsapp_not_connected"


def test_the_check_waits_between_looks(db, on_meta, graph):  # noqa: F811
    calls = len(graph.calls)
    service.check_connections(db)  # connecting just looked
    assert len(graph.calls) == calls


# ---------- the subscription itself ----------


def test_the_check_resubscribes_when_only_the_address_is_left(db, on_meta, graph):  # noqa: F811
    graph.subscribed = False  # the override still points here
    assert _check(db).status == "connected" and graph.subscribed and graph.override == HOOK


def test_admin_connect_subscribes_although_the_address_matches(client, tenant, graph, app_saved):  # noqa: F811
    graph.override = HOOK
    assert _connect(client, tenant).status_code == 200 and graph.subscribed


def test_connect_subscribes_although_the_address_matches(client, graph, meta_mode):  # noqa: F811
    graph.override = HOOK
    assert _sign_in(client).json()["state"] == "connected" and graph.subscribed


def test_a_subscribed_app_is_never_subscribed_again_without_its_address(db, on_meta, graph):  # noqa: F811
    """A plain subscribe clears the override, and messages would go to the other site for a moment."""
    graph.override, calls = None, len(graph.calls)
    _check(db)
    posts = [body for m, p, _, body, _ in graph.calls[calls:] if m == "POST" and p.endswith("subscribed_apps")]
    assert posts and all(posts) and graph.override == HOOK


# ---------- a passing fault at Meta ----------


def _due_soon(row):
    waited = datetime.now(timezone.utc) - row.checked_at
    return service.CHECK_EVERY - waited <= service.RETRY_SOON


@pytest.mark.parametrize("error", [(400, 131000), (503, 9999)])
def test_a_passing_fault_while_restoring_is_retried_within_minutes(db, on_meta, graph, error):  # noqa: F811
    graph.override, graph.errors = None, {("POST", f"{WABA}/subscribed_apps"): error}
    row = _check(db)
    assert (row.status, row.last_error) == ("needs_attention", "webhook_failed") and _due_soon(row)
    assert not graph.subscribed, "without the override the other site would get the messages"
    graph.errors = {}
    row.checked_at -= service.RETRY_SOON
    db.commit()
    service.check_connections(db)
    db.refresh(row)
    assert row.status == "connected" and graph.override == HOOK and graph.subscribed


def test_a_passing_fault_keeps_a_connection_whose_address_is_ours(db, on_meta, graph):  # noqa: F811
    graph.errors = {("GET", f"{WABA}/subscribed_apps"): (400, 131000)}
    row = _check(db)
    assert row.status == "connected" and graph.subscribed and _due_soon(row)


def test_a_lasting_refusal_waits_for_the_next_regular_check(db, on_meta, graph):  # noqa: F811
    graph.override, graph.override_fails = None, True
    assert not _due_soon(_check(db))


# ---------- Meta error 100 ----------


def _scope(*ids):
    return [{"scope": s, "target_ids": list(ids)} for s in meta.SCOPES]


@pytest.mark.parametrize("granular", [None, _scope(int(WABA)), [{"scope": s} for s in meta.SCOPES]])
def test_error_100_alone_does_not_disconnect(db, on_meta, graph, granular):  # noqa: F811
    graph.granular, graph.errors = granular, {("GET", SENDER_ID): (400, 100)}
    assert _check(db).status == "connected"


@pytest.mark.parametrize("scopes, granular", [(list(meta.SCOPES), _scope(111)), (list(meta.SCOPES), _scope()), ([], None)])
def test_error_100_disconnects_when_meta_confirms_it(db, on_meta, graph, scopes, granular):  # noqa: F811
    graph.scopes, graph.granular, graph.errors = scopes, granular, {("GET", SENDER_ID): (400, 100)}
    assert (_check(db).status, _row(db).last_error) == ("needs_reconnect", "access_removed")


def test_error_100_while_restoring_is_confirmed_too(db, on_meta, graph):  # noqa: F811
    graph.override, graph.granular = None, _scope(111)
    graph.errors = {("POST", f"{WABA}/subscribed_apps"): (400, 100)}
    assert (_check(db).status, _row(db).last_error) == ("needs_reconnect", "access_removed")


# ---------- a refused admin connection ----------


@pytest.mark.parametrize("refusal", ["blocked", "pin"])
def test_a_refused_admin_connection_leaves_no_subscription(client, db, tenant, graph, app_saved, refusal):  # noqa: F811
    if refusal == "blocked":
        graph.health = "BLOCKED"
    else:
        graph.errors = {("POST", f"{SENDER_ID}/register"): (400, 133005)}
    assert _connect(client, tenant, pin="482913").status_code == 409
    assert _row(db) is None and not graph.subscribed


@pytest.mark.parametrize("refusal", ["blocked", "pin"])
def test_a_refused_change_leaves_a_working_connection_alone(client, db, on_meta, graph, refusal):  # noqa: F811
    if refusal == "blocked":
        graph.health = "BLOCKED"
    else:
        graph.errors = {("POST", f"{SENDER_ID}/register"): (400, 133005)}
    assert _connect(client, on_meta, pin="482913").status_code == 409
    assert graph.subscribed and graph.override == HOOK
    assert _row(db).status == "connected" and _row(db).webhook_subscribed_at is not None


# ---------- marketing switched off inside WhatsApp (Meta 131050) ----------


def _send(db, tenant, patient):
    a = _drafted(db, patient)
    _approved(db, tenant, a)
    return a, outreach.send_action(db, a.id, NOON)


def _message(db, action):
    return db.scalar(select(Message).where(Message.action_id == action.id))


def _refused(message_id, **over):
    return {"metadata": {"phone_number_id": SENDER_ID},
            "statuses": [{"id": message_id, "status": "failed", "errors": [{"code": 131050}]}], **over}


def _stop_offers(client, db, tenant, patient):  # noqa: F811
    a, _ = _send(db, tenant, patient)
    m = _message(db, a)
    _hook(client, "messages", _refused(m.provider_message_id))
    return m.provider_message_id


def _no_weekly_limit(db, tenant):
    tenant.settings = {**tenant.settings, "max_messages_per_patient_per_7d": 10}
    db.flush()


def test_131050_blocks_marketing_only(client, db, on_meta, wording, make_patient):  # noqa: F811
    _no_weekly_limit(db, on_meta)
    p = make_patient(phone=PHONE)
    assert wording.wa_category == "marketing"
    _stop_offers(client, db, on_meta, p)
    db.refresh(p)
    assert patients.whatsapp_offers_stopped(db, p)
    # Not a STOP: nothing else changes.
    assert p.whatsapp_opted_out_at is None and p.sms_opted_out_at is None and _blocked(db, on_meta, p) is None



def test_a_utility_message_still_goes_out_after_131050(client, db, on_meta, wording, make_patient, graph):  # noqa: F811
    _no_weekly_limit(db, on_meta)
    p = make_patient(phone=PHONE)
    _stop_offers(client, db, on_meta, p)
    wording.wa_category = "utility"  # Meta decides the category
    db.flush()
    sent = len(graph.sent())
    _, result = _send(db, on_meta, make_patient(phone=PHONE))  # the block belongs to the number, so also to a relative
    assert result == "sent" and len(graph.sent()) == sent + 1


def test_an_answer_to_the_patient_still_goes_out_after_131050(client, db, on_meta, wording, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    _stop_offers(client, db, on_meta, p)
    _hook(client, "messages", _msg("What time do you open?"))
    assert outreach.check_eligibility(db, on_meta, p, "whatsapp", datetime.now(timezone.utc), conversational=True) is None


def test_an_offer_already_on_a_card_is_not_sent(client, db, on_meta, wording, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    a = _drafted(db, p)  # its marketing wording is chosen before Meta's refusal is known
    _approved(db, on_meta, a)
    patients.stop_whatsapp_offers(db, p.id, "wa_setting")
    assert outreach.send_action(db, a.id, NOON) == "blocked:whatsapp_offers_stopped"
    assert _message(db, a) is None


def test_cards_no_longer_pick_a_marketing_wording(client, db, on_meta, wording, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    _stop_offers(client, db, on_meta, p)
    assert "whatsapp" not in (_drafted(db, make_patient(phone=PHONE)).drafts or {})
    assert "whatsapp" in (_drafted(db, make_patient(phone="+33612000001")).drafts or {})


def test_stop_still_blocks_everything(client, db, on_meta, wording, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    wording.wa_category = "utility"
    a = _drafted(db, p)
    _approved(db, on_meta, a)
    _hook(client, "messages", _msg("STOP"))
    assert _blocked(db, on_meta, p) == "no_whatsapp_consent"
    assert outreach.send_action(db, a.id, NOON) != "sent"


def test_the_clinic_can_allow_offers_again(client, db, on_meta, wording, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    first = _stop_offers(client, db, on_meta, p)
    assert client.get(f"/api/patients/{p.id}/consent").json()["whatsapp"]["offers_stopped_at"]
    assert client.post(f"/api/patients/{p.id}/whatsapp-offers", json={"how": "phone"}).status_code == 200
    page = client.get(f"/api/patients/{p.id}/consent").json()
    assert page["whatsapp"]["offers_stopped_at"] is None
    assert [(h["channel"], h["granted"], h["source"]) for h in page["history"][:2]] == [
        ("wa_promo", True, "staff_phone"), ("wa_promo", False, "wa_setting")]
    _hook(client, "messages", _refused(first, x=1))  # Meta repeats the old receipt
    db.refresh(p)
    assert patients.whatsapp_offers_stopped(db, p) is None


def test_start_lifts_the_marketing_block(client, db, on_meta, wording, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    _stop_offers(client, db, on_meta, p)
    _hook(client, "messages", _msg("START", mid="wamid.start"))
    assert patients.whatsapp_offers_stopped(db, p) is None


def test_allowing_offers_never_undoes_a_stop(client, db, on_meta, wording, make_patient):  # noqa: F811
    p = make_patient(phone=PHONE)
    _stop_offers(client, db, on_meta, p)
    _hook(client, "messages", _msg("STOP"))
    assert client.post(f"/api/patients/{p.id}/whatsapp-offers", json={"how": "phone"}).status_code == 409
    db.refresh(p)
    assert p.whatsapp_opted_out_at is not None


def test_the_same_refusal_at_send_time_blocks_marketing_too(db, on_meta, wording, make_patient, monkeypatch):  # noqa: F811
    def refuse(*a, **k):
        raise ProviderError("Meta 131050", permanent=True)

    monkeypatch.setattr(meta.MetaGateway, "send", refuse)
    p = make_patient(phone=PHONE)
    a, _ = _send(db, on_meta, p)
    assert _message(db, a).status == "failed"
    db.refresh(p)
    assert patients.whatsapp_offers_stopped(db, p) and p.whatsapp_opted_out_at is None
