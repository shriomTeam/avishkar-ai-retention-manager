"""Connect WhatsApp: the sign-in, the checks against Meta, the webhooks, and what never leaves the server."""

import hashlib
import hmac
import json
import logging
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import decrypt_secret
from app.main import create_app
from app.modules import audit, tenancy
from app.modules import whatsapp_connect as wc
from app.modules.whatsapp_connect import meta, service
from app.modules.whatsapp_connect.meta import GraphClient, MetaError, MockClient
from app.modules.whatsapp_connect.models import WhatsAppAccount, WhatsAppWebhookSeen

SECRET = "mock-app-secret"


@pytest.fixture
def mock_mode(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "whatsapp_connect_mode", "mock")
    for k in ("meta_app_id", "meta_app_secret", "meta_es_config_id", "meta_webhook_verify_token"):
        monkeypatch.setattr(s, k, "")
    MockClient._failed.clear()
    meta.set_client(None)
    yield s
    meta.set_client(None)


@pytest.fixture
def client_for(db, mock_mode, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db

    def _client(email):
        c = TestClient(app)
        assert c.post("/api/auth/dev-login", json={"email": email}).status_code == 200
        return c

    return _client


def _audit(db, tenant_id):
    return db.scalars(select(audit.AuditEvent).where(audit.AuditEvent.tenant_id == tenant_id)).all()


def _owner_email(db, t):
    return next(u.email for u in tenancy.list_users(db, t.id) if u.role == "owner")


@pytest.fixture
def owner(db, tenant, client_for):
    return client_for(_owner_email(db, tenant))


@pytest.fixture
def other_tenant(db):
    return tenancy.create_tenant_with_owner(
        db, "Second Clinic", "", f"o2-{uuid.uuid4().hex[:6]}@example.com", "Owner"
    )


@pytest.fixture
def other_owner(db, other_tenant, client_for):
    return client_for(_owner_email(db, other_tenant))


def _connect(c, code="mock-ok", n=1, coexistence=False):
    return c.post(
        "/api/whatsapp/connect",
        json={
            "code": code,
            "waba_id": f"mock-waba-{n}",
            "phone_number_id": f"mock-phone-{n}",
            "coexistence": coexistence,
        },
    )


def _sign(raw: bytes, secret=SECRET) -> dict:
    return {
        "x-hub-signature-256": "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(),
        "content-type": "application/json",
    }


def _event(waba="mock-waba-1", event="PARTNER_REMOVED", stamp=1) -> bytes:
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": waba,
                    "time": stamp,
                    "changes": [{"field": "account_update", "value": {"event": event}}],
                }
            ],
        }
    ).encode()


def _raw(value: dict, entry_id="999-not-the-waba", field="account_update") -> bytes:
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [{"id": entry_id, "changes": [{"field": field, "value": value}]}],
        }
    ).encode()


def _post(c, raw: bytes, headers=None):
    return c.post("/webhooks/whatsapp/meta", content=raw, headers=_sign(raw) if headers is None else headers)


# ---------- webhooks: signature, verify token ----------


def test_a_correct_signature_is_accepted_and_changes_the_state(db, owner):
    assert _connect(owner).json()["state"] == "connected"
    r = _post(owner, _event())
    assert r.status_code == 200
    assert owner.get("/api/whatsapp/connect").json()["state"] == "needs_reconnect"


@pytest.mark.parametrize(
    "headers",
    [
        {},  # no signature
        {"x-hub-signature-256": "sha256=" + "0" * 64},  # wrong value
        {"x-hub-signature-256": "deadbeef"},  # no "sha256=" prefix
    ],
)
def test_a_wrong_or_missing_signature_is_rejected(db, owner, headers):
    assert _connect(owner).status_code == 200
    r = _post(owner, _event(), headers=headers)
    assert r.status_code == 403
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"  # nothing happened


def test_a_signature_of_another_body_or_secret_is_rejected(db, owner):
    assert _connect(owner).status_code == 200
    assert _post(owner, _event(), headers=_sign(_event(stamp=2))).status_code == 403
    assert _post(owner, _event(), headers=_sign(_event(), secret="another-secret")).status_code == 403
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"


def test_the_verify_token_handshake(owner):
    ok = owner.get(
        "/webhooks/whatsapp/meta",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "mock-verify-token",
            "hub.challenge": "1158201444",
        },
    )
    assert ok.status_code == 200 and ok.text == "1158201444"
    for params in (
        {"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"},
        {"hub.mode": "subscribe", "hub.challenge": "1"},
        {"hub.mode": "other", "hub.verify_token": "mock-verify-token", "hub.challenge": "1"},
    ):
        assert owner.get("/webhooks/whatsapp/meta", params=params).status_code == 403


def test_the_unset_placeholder_is_not_a_secret(monkeypatch):
    """Terraform stores an empty secret as the word "unset". It must never count as a real app secret."""
    s = get_settings()
    for k, v in (
        ("whatsapp_connect_mode", "meta"),
        ("meta_app_id", "123"),
        ("meta_app_secret", "unset"),
        ("meta_es_config_id", "456"),
        ("meta_webhook_verify_token", "unset"),
    ):
        monkeypatch.setattr(s, k, v)
    assert (
        meta.mode() == "off"
        and meta.app_secret() == ""
        and meta.signature_ok(b"x", "sha256=" + "0" * 64) is False
    )


# ---------- webhooks: duplicates, retries, unknown ids, other events ----------


def test_the_same_webhook_twice_changes_things_once(db, tenant, owner):
    _connect(owner)
    raw = _event()
    assert service.handle_webhook(db, raw) == 1
    first = db.scalars(select(WhatsAppAccount)).first().status
    # the owner connects again, then Meta repeats the old webhook: it must not undo that
    assert _connect(owner, code="mock-ok").json()["state"] == "connected"
    assert service.handle_webhook(db, raw) == 0
    assert first == "needs_reconnect" and owner.get("/api/whatsapp/connect").json()["state"] == "connected"
    assert _post(owner, raw).status_code == 200  # and over HTTP the repeat is just acknowledged


def test_a_webhook_that_fails_is_processed_when_meta_retries(db, owner, monkeypatch):
    _connect(owner)
    raw = _event()
    sp = db.begin_nested()
    monkeypatch.setattr(service.audit, "record", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        service.handle_webhook(db, raw)
    sp.rollback()  # the request failed: its transaction, including the "seen" mark, is gone
    monkeypatch.undo()
    assert service.handle_webhook(db, raw) == 1
    assert owner.get("/api/whatsapp/connect").json()["state"] == "needs_reconnect"


def test_unknown_ids_are_ignored(db, owner):
    _connect(owner)
    assert _post(owner, _event(waba="999999")).status_code == 200
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"


def test_message_and_delivery_events_are_acknowledged_and_not_stored(db, owner, caplog):
    _connect(owner)
    raw = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "mock-waba-1",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messages": [{"from": "15551234567", "text": {"body": "PRIVATE WORDS"}}],
                                "statuses": [{"status": "delivered"}],
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()
    with caplog.at_level(logging.DEBUG):
        assert _post(owner, raw).status_code == 200
    assert db.scalar(select(func.count()).select_from(WhatsAppWebhookSeen)) == 0
    assert "PRIVATE WORDS" not in caplog.text and "15551234567" not in caplog.text
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"


def test_bad_json_and_a_big_body_do_not_crash(owner):
    assert _post(owner, b"not json").status_code == 200
    big = b"x" * (service_limit() + 1)
    assert _post(owner, big).status_code == 413


def service_limit():
    from app.modules.whatsapp_connect.router import MAX_WEBHOOK_BYTES

    return MAX_WEBHOOK_BYTES


def test_a_restriction_event_asks_for_attention_not_a_reconnect(db, owner):
    _connect(owner)
    assert service.handle_webhook(db, _event(event="DISABLED_UPDATE")) == 1
    v = owner.get("/api/whatsapp/connect").json()
    assert v["state"] == "needs_attention" and v["error"] == "account_restricted"


# ---------- connect: who may, what is checked ----------


def test_staff_and_custom_roles_cannot_connect_retry_or_disconnect(db, tenant, owner, client_for):
    email = f"s-{uuid.uuid4().hex[:6]}@example.com"
    assert owner.post("/api/team", json={"email": email, "role": "staff"}).status_code == 201
    staff = client_for(email)
    role = owner.post(
        "/api/roles", json={"name": "Connections", "permissions": ["connections.manage"]}
    ).json()
    email2 = f"c-{uuid.uuid4().hex[:6]}@example.com"
    assert (
        owner.post("/api/team", json={"email": email2, "role": "custom", "role_id": role["id"]}).status_code
        == 201
    )
    for c in (staff, client_for(email2)):
        assert _connect(c).status_code == 403
        assert c.post("/api/whatsapp/connect/retry", json={}).status_code == 403
        assert c.post("/api/whatsapp/connect/disconnect").status_code == 403
        assert c.get("/api/whatsapp/connect").status_code == 200  # anyone signed in may look
        assert c.get("/api/whatsapp/connect/config").status_code == 200
    assert db.scalar(select(func.count()).select_from(WhatsAppAccount)) == 0


def test_signed_out_is_refused(mock_mode):
    c = TestClient(create_app())
    assert c.get("/api/whatsapp/connect").status_code == 401
    assert _connect(c).status_code == 401


def test_connect_checks_everything_with_meta_and_saves_the_proof(db, tenant, owner):
    v = _connect(owner).json()
    assert v["state"] == "connected" and v["display_number"] and v["verified_name"] == "Mock Clinic"
    assert v["business_id"] == "mock-business-1"
    row = db.scalars(select(WhatsAppAccount)).one()
    assert (
        row.tenant_id == tenant.id
        and row.token_verified_at
        and row.webhook_subscribed_at
        and row.registered_at
    )
    assert row.connected_by.endswith("@example.com")
    assert decrypt_secret(row.token_enc) == "mock-token:mock-ok" and len(decrypt_secret(row.pin_enc)) == 6
    assert any(e.event_type == "whatsapp_connected" for e in _audit(db, tenant.id))


def test_an_expired_or_bad_code_saves_nothing(db, owner):
    r = _connect(owner, code="mock-expired")
    assert r.status_code == 400 and "expired" in r.json()["detail"]
    assert _connect(owner, code="mock-invalid").status_code == 400
    assert _connect(owner, code="not-from-meta").status_code == 400
    assert db.scalar(select(func.count()).select_from(WhatsAppAccount)) == 0
    assert owner.get("/api/whatsapp/connect").json()["state"] == "not_connected"


def test_ids_from_the_browser_are_not_trusted(db, owner):
    # the token has no access to that account
    assert _connect(owner, code="mock-no-access").status_code == 403
    # the account is the token's, but the number is not on it
    assert _connect(owner, code="mock-wrong-account").status_code == 403
    # an account that the token never saw, and a number that belongs to another account
    r = owner.post(
        "/api/whatsapp/connect",
        json={"code": "mock-ok", "waba_id": "mock-waba-1", "phone_number_id": "mock-phone-2"},
    )
    assert r.status_code == 403
    assert db.scalar(select(func.count()).select_from(WhatsAppAccount)) == 0


def test_ids_must_be_plain_ids(owner):
    for bad in ("", "a b", "x" * 41, "../x", "<script>"):
        r = owner.post(
            "/api/whatsapp/connect", json={"code": "mock-ok", "waba_id": bad, "phone_number_id": "1"}
        )
        assert r.status_code == 422


def test_real_mode_takes_only_numeric_ids(db, tenant, owner, monkeypatch):
    class Real(MockClient):
        pass

    s = get_settings()
    for k, v in (
        ("whatsapp_connect_mode", "meta"),
        ("meta_app_id", "1"),
        ("meta_app_secret", "s"),
        ("meta_es_config_id", "2"),
        ("meta_webhook_verify_token", "t"),
    ):
        monkeypatch.setattr(s, k, v)
    meta.set_client(Real())
    assert _connect(owner).status_code == 400  # "mock-waba-1" is not a Meta id


def test_a_second_connect_while_connected_is_refused(owner):
    assert _connect(owner).status_code == 200
    r = _connect(owner, n=2)
    assert r.status_code == 409 and "already connected" in r.json()["detail"]


# ---------- one number, one clinic ----------


def test_a_number_or_account_in_use_by_another_clinic_is_rejected_without_naming_it(
    db, owner, other_owner, other_tenant
):
    assert _connect(owner).status_code == 200
    for payload in ({"waba_id": "mock-waba-1", "phone_number_id": "mock-phone-1"},):
        r = other_owner.post(
            "/api/whatsapp/connect", json={"code": "mock-ok", "coexistence": False, **payload}
        )
        assert r.status_code == 409
        assert "Test Clinic" not in r.text and "clinic" not in r.json()["detail"].lower()
    assert other_owner.get("/api/whatsapp/connect").json()["state"] == "not_connected"
    assert db.scalar(select(func.count()).select_from(WhatsAppAccount)) == 1


def test_an_account_that_is_taken_with_another_number_is_also_rejected(db, tenant, other_tenant, other_owner):
    class TwoNumbers(MockClient):
        def waba_phone_numbers(self, token, waba_id):
            return [
                {"id": "mock-phone-1", "display_phone_number": "+1 555 0100", "verified_name": "A"},
                {"id": "mock-phone-9", "display_phone_number": "+1 555 0109", "verified_name": "B"},
            ]

    meta.set_client(TwoNumbers())
    db.add(
        WhatsAppAccount(
            tenant_id=tenant.id,
            waba_id="mock-waba-1",
            phone_number_id="mock-phone-9",
            status="connected",
            coexistence=True,
        )
    )
    db.flush()
    r = other_owner.post(
        "/api/whatsapp/connect",
        json={"code": "mock-ok", "waba_id": "mock-waba-1", "phone_number_id": "mock-phone-1"},
    )
    assert r.status_code == 409


def test_two_clinics_racing_for_one_number_get_a_clean_error(db, tenant, other_tenant, owner, monkeypatch):
    """Both pass the check; the unique index lets one win. The loser sees the same plain message."""
    real = service._new_pin

    def rival_wins_first():
        db.add(
            WhatsAppAccount(
                tenant_id=other_tenant.id,
                waba_id="mock-waba-1",
                phone_number_id="mock-phone-1",
                status="connected",
                coexistence=True,
            )
        )
        db.flush()
        return real()

    monkeypatch.setattr(service, "_new_pin", rival_wins_first)
    r = _connect(owner)
    assert r.status_code == 409 and r.json()["detail"] == service.IN_USE
    assert (
        "Second Clinic" not in r.text
        and "unique" not in r.text.lower()
        and "constraint" not in r.text.lower()
    )


def test_each_clinic_sees_only_its_own_connection(db, owner, other_owner):
    _connect(owner, n=1)
    assert other_owner.get("/api/whatsapp/connect").json() == {"state": "not_connected"}
    assert _connect(other_owner, n=2).status_code == 200
    mine = owner.get("/api/whatsapp/connect").json()
    assert mine["phone_number_id"] == "mock-phone-1"
    # one clinic's webhook never moves the other's state
    assert service.handle_webhook(db, _event(waba="mock-waba-2")) == 1
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"
    assert other_owner.get("/api/whatsapp/connect").json()["state"] == "needs_reconnect"
    # and one clinic cannot disconnect or retry the other's
    assert other_owner.post("/api/whatsapp/connect/disconnect").status_code == 200
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"


# ---------- partial failure, retry, reconnect ----------


def test_a_failed_step_is_shown_never_as_connected_and_a_retry_finishes(db, owner):
    v = _connect(owner, code="mock-subscribe-fails").json()
    assert (
        v["state"] == "needs_attention"
        and v["failed_step"] == "subscribe"
        and v["error"] == "subscribe_failed"
    )
    row = db.scalars(select(WhatsAppAccount)).one()
    assert row.webhook_subscribed_at is None and row.registered_at is None and row.connected_at is None
    v = owner.post("/api/whatsapp/connect/retry", json={}).json()
    assert v["state"] == "connected" and v["failed_step"] is None and v["error"] is None


def test_a_retry_skips_the_steps_that_already_worked(db, owner):
    calls = []

    class Counting(MockClient):
        def subscribe(self, token, waba_id, phone_number_id):
            calls.append("subscribe")

        def register(self, token, phone_number_id, pin):
            calls.append("register")
            if calls.count("register") == 1:
                raise MetaError("failed")

    meta.set_client(Counting())
    assert _connect(owner).json()["state"] == "needs_attention"
    assert owner.post("/api/whatsapp/connect/retry", json={}).json()["state"] == "connected"
    assert (
        owner.post("/api/whatsapp/connect/retry", json={}).json()["state"] == "connected"
    )  # nothing left to do
    assert calls == ["subscribe", "register", "subscribe", "register"]  # the subscription is looked at every time


def test_a_register_failure_can_be_retried(owner):
    v = _connect(owner, code="mock-register-fails").json()
    assert v["state"] == "needs_attention" and v["failed_step"] == "register"
    assert owner.post("/api/whatsapp/connect/retry", json={}).json()["state"] == "connected"


def test_a_number_with_its_own_pin_asks_the_owner_for_it(db, owner):
    v = _connect(owner, code="mock-pin-needed").json()
    assert v["state"] == "needs_attention" and v["needs_pin"] is True
    again = owner.post("/api/whatsapp/connect/retry", json={}).json()
    assert again["needs_pin"] is True  # our random PIN is still wrong
    assert owner.post("/api/whatsapp/connect/retry", json={"pin": "12ab56"}).status_code == 422
    done = owner.post("/api/whatsapp/connect/retry", json={"pin": "123456"}).json()
    assert done["state"] == "connected" and done["needs_pin"] is False
    row = db.scalars(select(WhatsAppAccount)).one()
    assert row.pin_enc != "123456" and decrypt_secret(row.pin_enc) == "123456"


def test_a_token_meta_refuses_means_needs_reconnect(db, owner):
    class Revoked(MockClient):
        def subscribe(self, token, waba_id, phone_number_id):
            raise MetaError("invalid_token")

    meta.set_client(Revoked())
    v = _connect(owner).json()
    assert v["state"] == "needs_reconnect" and v["error"] == "invalid_token"
    r = owner.post("/api/whatsapp/connect/retry", json={})
    assert r.status_code == 409  # a retry cannot fix it: it needs a new sign-in


def test_connect_again_updates_the_row_of_a_clinic_that_needs_attention_or_reconnect(db, owner):
    assert _connect(owner, code="mock-subscribe-fails").json()["state"] == "needs_attention"
    first = db.scalars(select(WhatsAppAccount)).one().id
    assert _connect(owner, code="mock-ok").json()["state"] == "connected"  # not "already in use"
    assert service.handle_webhook(db, _event()) == 1
    assert owner.get("/api/whatsapp/connect").json()["state"] == "needs_reconnect"
    assert _connect(owner, code="mock-ok").json()["state"] == "connected"
    rows = db.scalars(select(WhatsAppAccount)).all()
    assert [r.id for r in rows] == [first] and rows[0].status == "connected"


def test_reconnecting_with_a_different_number_resets_its_steps(db, owner):
    assert _connect(owner, code="mock-register-fails", n=1).json()["state"] == "needs_attention"
    v = _connect(owner, code="mock-ok", n=3).json()
    assert v["state"] == "connected" and v["phone_number_id"] == "mock-phone-3"
    assert db.scalar(select(func.count()).select_from(WhatsAppAccount)) == 1


def test_a_failed_reconnect_leaves_the_old_row_alone(db, owner):
    _connect(owner)
    service.handle_webhook(db, _event())
    assert _connect(owner, code="mock-expired").status_code == 400
    assert owner.get("/api/whatsapp/connect").json()["state"] == "needs_reconnect"


def test_coexistence_numbers_are_not_registered(db, owner, mock_mode, monkeypatch):
    monkeypatch.setattr(mock_mode, "whatsapp_coexistence", True)
    calls = []

    class Spy(MockClient):
        def register(self, token, phone_number_id, pin):
            calls.append("register")

    meta.set_client(Spy())
    v = _connect(owner, code="mock-coex", coexistence=True).json()
    row = db.scalars(select(WhatsAppAccount)).one()
    assert v["state"] == "connected" and v["coexistence"] is True and calls == []
    assert row.registered_at is None and row.pin_enc is None


# ---------- disconnect ----------


def test_disconnect_clears_the_secrets_and_frees_the_number(db, owner, other_owner):
    _connect(owner)
    assert owner.post("/api/whatsapp/connect/disconnect").json() == {"state": "not_connected"}
    row = db.scalars(select(WhatsAppAccount)).one()
    assert row.status == "disconnected" and row.token_enc is None and row.disconnected_at
    assert row.pin_enc is not None  # kept, encrypted: the number still has it at Meta
    assert owner.get("/api/whatsapp/connect").json() == {"state": "not_connected"}
    assert _connect(other_owner).status_code == 200  # the number is free again
    assert _connect(owner, n=2).status_code == 200  # and the first clinic may connect another


def test_disconnect_works_even_when_meta_cannot_be_reached(db, owner):
    _connect(owner)

    class Down(MockClient):
        def unsubscribe(self, token, waba_id, phone_number_id, elsewhere=False):
            raise MetaError("failed")

    meta.set_client(Down())
    assert owner.post("/api/whatsapp/connect/disconnect").status_code == 200
    assert db.scalars(select(WhatsAppAccount)).one().status == "disconnected"


def test_disconnect_with_nothing_connected(owner):
    assert owner.post("/api/whatsapp/connect/disconnect").status_code == 404
    assert owner.post("/api/whatsapp/connect/retry", json={}).status_code == 404


# ---------- secrets never leave ----------


def test_no_response_or_log_holds_the_token_or_the_pin(db, owner, caplog):
    with caplog.at_level(logging.DEBUG):
        bodies = [
            _connect(owner, code="mock-pin-needed").text,
            owner.get("/api/whatsapp/connect").text,
            owner.get("/api/whatsapp/connect/config").text,
            owner.get("/api/connections").text,
            owner.post("/api/whatsapp/connect/retry", json={"pin": "123456"}).text,
            _post(owner, _event()).text,
            owner.get("/api/whatsapp/connect").text,
        ]
    row = db.scalars(select(WhatsAppAccount)).one()
    secrets_ = ["mock-token", row.token_enc, row.pin_enc, "123456", decrypt_secret(row.token_enc or "")]
    everything = "\n".join(bodies) + caplog.text
    for secret in filter(None, secrets_):
        assert secret not in everything
    assert "token" not in " ".join(json.loads(bodies[1]).keys()).lower() and "pin_enc" not in everything


def test_the_secrets_are_encrypted_at_rest(db, owner):
    _connect(owner)
    raw = db.execute(select(WhatsAppAccount.token_enc, WhatsAppAccount.pin_enc)).one()
    assert "mock-token" not in raw[0] and raw[0].startswith("gAAAA") and raw[1].startswith("gAAAA")


def test_the_audit_log_names_no_number_or_token(db, tenant, owner):
    _connect(owner)
    owner.post("/api/whatsapp/connect/disconnect")
    events = [e for e in _audit(db, tenant.id) if e.event_type.startswith("whatsapp")]
    assert {e.event_type for e in events} == {"whatsapp_connected", "whatsapp_disconnected"}
    for e in events:
        assert "mock" not in e.summary and "555" not in e.summary and "mock" not in json.dumps(e.meta)


# ---------- config: off, mock, and never mock in production ----------


def test_the_app_starts_with_no_meta_settings_and_says_not_available(db, tenant, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "auth_mode", "dev")
    monkeypatch.setattr(s, "whatsapp_connect_mode", "meta")
    for k in ("meta_app_id", "meta_app_secret", "meta_es_config_id", "meta_webhook_verify_token"):
        monkeypatch.setattr(s, k, "")
    app = create_app()  # starts normally
    app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app)
    assert c.post("/api/auth/dev-login", json={"email": _owner_email(db, tenant)}).status_code == 200
    assert c.get("/api/whatsapp/connect/config").json() == {
        "available": False,
        "mode": "off",
        "app_id": "",
        "config_id": "",
        "graph_version": s.meta_graph_version,
        "coexistence": False,
    }
    assert c.get("/api/whatsapp/connect").json() == {"state": "unavailable"}
    assert _connect(c).status_code == 503
    wa = next(x for x in c.get("/api/connections").json()["channels"] if x["key"] == "whatsapp")
    assert wa["state"] == "unavailable" and wa["healthy"] is False
    assert (
        c.get(
            "/webhooks/whatsapp/meta",
            params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"},
        ).status_code
        == 403
    )
    assert _post(c, b"{}").status_code == 503


def test_with_meta_settings_the_config_gives_only_public_values(monkeypatch):
    s = get_settings()
    for k, v in (
        ("whatsapp_connect_mode", "meta"),
        ("meta_app_id", "111"),
        ("meta_app_secret", "TOPSECRET"),
        ("meta_es_config_id", "222"),
        ("meta_webhook_verify_token", "ALSOSECRET"),
    ):
        monkeypatch.setattr(s, k, v)
    cfg = service.config()
    assert cfg["available"] and cfg["app_id"] == "111" and cfg["config_id"] == "222"
    assert "TOPSECRET" not in json.dumps(cfg) and "ALSOSECRET" not in json.dumps(cfg)


@pytest.mark.parametrize("env", ["production", "prod", "dev", "staging", ""])
def test_mock_mode_cannot_be_enabled_outside_a_laptop(monkeypatch, env):
    s = get_settings()
    monkeypatch.setattr(s, "whatsapp_connect_mode", "mock")
    monkeypatch.setattr(s, "env", env)
    with pytest.raises(RuntimeError):
        create_app()
    with pytest.raises(RuntimeError):
        wc.check_config()
    meta.set_client(None)
    with pytest.raises(RuntimeError):
        meta.client()


def test_the_mock_signing_secret_is_not_used_outside_a_laptop(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "whatsapp_connect_mode", "mock")
    monkeypatch.setattr(s, "env", "production")
    monkeypatch.setattr(s, "meta_app_secret", "")
    assert meta.app_secret() == "" and meta.signature_ok(b"x", _sign(b"x")["x-hub-signature-256"]) is False


def test_the_mock_never_calls_the_network(db, owner, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network call")

    monkeypatch.setattr(httpx, "request", boom)
    monkeypatch.setattr(httpx, "get", boom)
    assert _connect(owner).status_code == 200


# ---------- the real client's reading of Meta's answers ----------


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def _graph(monkeypatch, status, body):
    s = get_settings()
    for k, v in (
        ("meta_app_id", "1"),
        ("meta_app_secret", "s"),
        ("meta_es_config_id", "2"),
        ("meta_webhook_verify_token", "t"),
    ):
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(httpx, "request", lambda *a, **k: _Resp(status, body))
    monkeypatch.setattr(httpx, "get", lambda *a, **k: _Resp(status, body))
    return GraphClient(s)


def test_graph_client_reads_meta_answers(monkeypatch):
    g = _graph(monkeypatch, 200, {"access_token": "T0K"})
    assert g.exchange_code("c") == "T0K"
    g = _graph(monkeypatch, 400, {"error": {"message": "This authorization code has expired.", "code": 100}})
    with pytest.raises(MetaError) as e:
        g.exchange_code("c")
    assert e.value.code == "expired_code"
    g = _graph(monkeypatch, 400, {"error": {"message": "Invalid verification code format.", "code": 100}})
    with pytest.raises(MetaError) as e:
        g.exchange_code("c")
    assert e.value.code == "invalid_code"
    for status, body, code in (
        (401, {"error": {"code": 190}}, "invalid_token"),
        (400, {"error": {"code": 133005}}, "pin_required"),
        (500, {}, "failed"),
    ):
        g = _graph(monkeypatch, status, body)
        with pytest.raises(MetaError) as e:
            g.register("tok", "123", "111111")
        assert e.value.code == code and str(e.value) == code  # a code, never Meta's text


def test_graph_client_reads_the_accounts_a_token_may_use(monkeypatch):
    g = _graph(
        monkeypatch,
        200,
        {
            "data": {
                "is_valid": True,
                "granular_scopes": [
                    {"scope": "whatsapp_business_management", "target_ids": ["111", "222"]},
                    {"scope": "business_management", "target_ids": ["999"]},
                ],
            }
        },
    )
    assert g.wabas_of_token("t") == {"111", "222"}
    g = _graph(monkeypatch, 200, {"data": {"is_valid": False}})
    with pytest.raises(MetaError):
        g.wabas_of_token("t")


# ---------- review fixes: PIN kept, re-check before Connected, payload routing ----------


def test_disconnect_keeps_the_pin_and_reconnecting_the_same_number_reuses_it(db, tenant, owner):
    _connect(owner)
    first = db.scalars(select(WhatsAppAccount)).one()
    pin = decrypt_secret(first.pin_enc)
    owner.post("/api/whatsapp/connect/disconnect")
    seen = []

    class Watching(MockClient):
        def register(self, token, phone_number_id, pin_):
            seen.append(pin_)
            super().register(token, phone_number_id, pin_)

    meta.set_client(Watching())
    assert _connect(owner).json()["state"] == "connected"
    assert seen == [pin]  # Meta knows this PIN already, so a new random one would have been refused
    rows = db.scalars(select(WhatsAppAccount).where(WhatsAppAccount.status != "disconnected")).all()
    assert len(rows) == 1 and decrypt_secret(rows[0].pin_enc) == pin


def test_the_kept_pin_is_not_used_for_another_number_or_another_clinic(
    db, tenant, other_tenant, owner, other_owner
):
    _connect(owner, n=1)
    pin = decrypt_secret(db.scalars(select(WhatsAppAccount)).one().pin_enc)
    owner.post("/api/whatsapp/connect/disconnect")
    assert _connect(owner, n=2).json()["state"] == "connected"  # another number: its own PIN
    owner.post("/api/whatsapp/connect/disconnect")
    assert _connect(other_owner, n=1).json()["state"] == "connected"  # another clinic: not this clinic's PIN
    pins = {
        (r.tenant_id, r.phone_number_id): decrypt_secret(r.pin_enc)
        for r in db.scalars(select(WhatsAppAccount)).all()
    }
    assert pins[(other_tenant.id, "mock-phone-1")] != pin
    assert pins[(tenant.id, "mock-phone-2")] != pin


def test_a_pin_the_owner_typed_is_kept_through_a_disconnect(db, owner):
    _connect(owner, code="mock-pin-needed")
    assert owner.post("/api/whatsapp/connect/retry", json={"pin": "123456"}).json()["state"] == "connected"
    owner.post("/api/whatsapp/connect/disconnect")
    assert _connect(owner, code="mock-pin-needed").json()["state"] == "connected"  # no PIN asked again


def test_the_kept_pin_is_encrypted_and_never_returned(db, owner, caplog):
    _connect(owner)
    row = db.scalars(select(WhatsAppAccount)).one()
    pin = decrypt_secret(row.pin_enc)
    r = owner.post("/api/whatsapp/connect/disconnect")
    db.refresh(row)
    assert pin not in row.pin_enc and pin not in r.text and row.token_enc is None
    assert pin not in owner.get("/api/whatsapp/connect").text


def test_try_again_does_not_show_connected_when_meta_has_restricted_the_account(db, owner):
    _connect(owner)
    assert service.handle_webhook(db, _event(event="ACCOUNT_VIOLATION")) == 1
    state = {"v": "BLOCKED"}

    class Health(MockClient):
        def can_send(self, token, phone_number_id):
            return state["v"]

    meta.set_client(Health())
    v = owner.post("/api/whatsapp/connect/retry", json={}).json()
    assert (
        v["state"] == "needs_attention" and v["error"] == "account_restricted" and v["failed_step"] == "check"
    )
    state["v"] = "AVAILABLE"
    assert owner.post("/api/whatsapp/connect/retry", json={}).json()["state"] == "connected"


def test_a_limited_number_is_connected_and_an_unreadable_check_is_not(db, owner):
    state = {"v": "LIMITED"}

    class Health(MockClient):
        def can_send(self, token, phone_number_id):
            if state["v"] == "ERR":
                raise MetaError("failed")
            return state["v"]

    meta.set_client(Health())
    assert _connect(owner).json()["state"] == "connected"  # limited is still allowed to send
    owner.post("/api/whatsapp/connect/disconnect")
    state["v"] = "ERR"
    v = _connect(owner).json()
    assert v["state"] == "needs_attention" and v["failed_step"] == "check" and v["error"] == "check_failed"


def test_a_blocked_number_is_never_connected_on_the_first_try_either(db, owner):
    v = _connect(owner, code="mock-blocked").json()
    assert v["state"] == "needs_attention" and v["error"] == "account_restricted"


def test_graph_client_reads_the_health_status(monkeypatch):
    for answer, want in (("AVAILABLE", "AVAILABLE"), ("LIMITED", "LIMITED"), ("BLOCKED", "BLOCKED")):
        g = _graph(monkeypatch, 200, {"id": "1", "health_status": {"can_send_message": answer}})
        assert g.can_send("tok", "1") == want
    for body in ({"id": "1"}, {"health_status": {}}, {"health_status": {"can_send_message": "???"}}):
        with pytest.raises(MetaError):
            _graph(monkeypatch, 200, body).can_send("tok", "1")
    with pytest.raises(MetaError) as e:
        _graph(monkeypatch, 401, {"error": {"code": 190}}).can_send("tok", "1")
    assert e.value.code == "invalid_token"


def test_a_reinstated_account_is_not_treated_as_a_restriction(db, owner):
    _connect(owner)
    ban = lambda state: _raw(  # noqa: E731
        {
            "event": "DISABLED_UPDATE",
            "ban_info": {"waba_ban_state": state, "waba_ban_date": "April 17, 2025"},
        },
        entry_id="mock-waba-1",
    )
    assert service.handle_webhook(db, ban("REINSTATE")) == 0
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"
    assert service.handle_webhook(db, ban("DISABLE")) == 1
    assert owner.get("/api/whatsapp/connect").json()["error"] == "account_restricted"


def test_account_restriction_events_restrict_unless_the_list_is_empty(db, owner):
    _connect(owner)
    lifted = _raw({"event": "ACCOUNT_RESTRICTION", "restriction_info": []}, entry_id="mock-waba-1")
    assert service.handle_webhook(db, lifted) == 0
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"
    active = _raw(
        {
            "event": "ACCOUNT_RESTRICTION",
            "restriction_info": [{"restriction_type": "RESTRICTED_BIZ_INITIATED_MESSAGING", "expiration": 1}],
        },
        entry_id="mock-waba-1",
    )
    assert service.handle_webhook(db, active) == 1
    assert owner.get("/api/whatsapp/connect").json()["state"] == "needs_attention"


def test_partner_events_are_routed_by_waba_info_not_by_entry_id(db, owner):
    _connect(owner)
    removed = _raw(
        {"event": "PARTNER_REMOVED", "waba_info": {"waba_id": "mock-waba-1", "owner_business_id": "7"}}
    )
    assert service.handle_webhook(db, removed) == 1  # entry.id is some other id, as in Meta's samples
    assert owner.get("/api/whatsapp/connect").json()["state"] == "needs_reconnect"


def test_waba_info_wins_over_entry_id_and_entry_id_is_the_fallback(
    db, tenant, other_tenant, owner, other_owner
):
    _connect(owner, n=1)
    _connect(other_owner, n=2)
    # entry.id names the second clinic's account, waba_info names the first: the first one is meant
    ev = _raw({"event": "PARTNER_REMOVED", "waba_info": {"waba_id": "mock-waba-1"}}, entry_id="mock-waba-2")
    assert service.handle_webhook(db, ev) == 1
    assert owner.get("/api/whatsapp/connect").json()["state"] == "needs_reconnect"
    assert other_owner.get("/api/whatsapp/connect").json()["state"] == "connected"
    # no waba_info (ACCOUNT_DELETED): entry.id is the account
    assert service.handle_webhook(db, _raw({"event": "ACCOUNT_DELETED"}, entry_id="mock-waba-2")) == 1
    assert other_owner.get("/api/whatsapp/connect").json()["state"] == "needs_reconnect"


def test_an_unknown_waba_info_does_not_fall_back_to_another_clinic_through_entry_id(db, owner):
    _connect(owner)
    ev = _raw({"event": "PARTNER_REMOVED", "waba_info": {"waba_id": "someone-else"}}, entry_id="mock-waba-1")
    assert service.handle_webhook(db, ev) == 0
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"
