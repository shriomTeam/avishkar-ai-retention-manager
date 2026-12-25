"""SMS number and email sender setup. Twilio and SendGrid are faked: nothing real is bought or sent."""

import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.security import Principal, current_principal, require_owner
from app.main import create_app
from app.modules import actions, outreach
from app.modules.actions.service import approve
from app.modules.outreach import email_config, numbers


@pytest.fixture
def client(db, tenant):
    """API client acting as the owner of the test clinic, using the test transaction."""
    owner = next(u for u in __import__("app.modules.tenancy", fromlist=["list_users"]).list_users(db, tenant.id))
    principal = Principal(owner.id, tenant.id, "owner", owner.email)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: principal
    app.dependency_overrides[require_owner] = lambda: principal
    return TestClient(app)


class FakeTwilio:
    """Records what the code asks Twilio to do. Buying is counted so tests can prove nothing was bought."""

    def __init__(self, pool=()):
        self.bought, self.pool, self.released = [], list(pool), []
        self.incoming_phone_numbers = SimpleNamespace(
            list=lambda limit=0, phone_number=None: [
                SimpleNamespace(sid=sid, phone_number=num, friendly_name=name, capabilities={"sms": True},
                                delete=lambda num=num: self.released.append(num))
                for sid, num, name in self.pool if phone_number in (None, num)],
            create=self._create,
        )
        self.api = SimpleNamespace(accounts=lambda sid: SimpleNamespace(fetch=lambda: SimpleNamespace(status="active", type="Full")))

    def _create(self, phone_number, friendly_name):
        self.bought.append(phone_number)
        return SimpleNamespace(sid="PN" + "a" * 32, phone_number=phone_number)


def _sid(n):
    return "PN" + f"{n:032x}"


@pytest.fixture
def twilio(monkeypatch):
    fake = FakeTwilio(pool=[(_sid(1), "+16025550111", "retention: pool"), (_sid(2), "+16025550999", "Main office line")])
    monkeypatch.setattr(numbers, "enabled", lambda: True)
    monkeypatch.setattr(numbers, "_client", lambda: fake)
    monkeypatch.setattr(numbers, "_prepare", lambda sid, label: {"sid": sid, "number": next((n for s, n, _ in fake.pool if s == sid), "+16025551234"), "messaging_service": None})
    return fake


def test_clinic_sees_only_pool_numbers_that_are_free(client, twilio, db, tenant):
    got = client.get("/api/sms/numbers").json()["numbers"]
    assert [n["number"] for n in got] == ["+16025550111"]  # "Main office line" is not meant for clinics

    other = outreach_tenant(db, "+16025550111")  # another clinic takes it
    assert client.get("/api/sms/numbers").json()["numbers"] == []
    assert other.sms_from_number == "+16025550111"


def outreach_tenant(db, number):
    from app.modules.tenancy import create_tenant_with_owner

    t = create_tenant_with_owner(db, "Other Clinic", "", f"o{uuid.uuid4().hex[:6]}@example.com", "O")
    t.sms_from_number = number
    db.flush()
    return t


def test_use_a_pool_number_and_refuse_others(client, twilio, tenant):
    assert client.post("/api/sms/use", json={"sid": _sid(2)}).status_code == 400  # not in the pool
    r = client.post("/api/sms/use", json={"sid": _sid(1)})
    assert r.status_code == 200 and tenant.sms_from_number == "+16025550111"


def test_cannot_take_a_number_of_another_clinic(client, twilio, db):
    outreach_tenant(db, "+16025550111")
    assert client.post("/api/sms/use", json={"sid": _sid(1)}).status_code == 409  # "already used by another clinic"


def test_buying_needs_confirmation_and_never_happens_by_accident(client, twilio, tenant):
    assert client.post("/api/sms/buy", json={"phone_number": "+16025551234"}).status_code == 400
    assert twilio.bought == []

    tenant.sms_from_number = "+16025550111"  # already has a number
    r = client.post("/api/sms/buy", json={"phone_number": "+16025551234", "confirm_monthly_charge": True})
    assert r.status_code == 409 and twilio.bought == []

    r = client.post("/api/sms/buy", json={"phone_number": "+16025551234", "confirm_monthly_charge": True, "replace": True})
    assert r.status_code == 201 and twilio.bought == ["+16025551234"]
    assert tenant.sms_from_number == "+16025551234"


def test_buying_rejects_non_us_numbers(client, twilio):
    assert client.post("/api/sms/buy", json={"phone_number": "+447700900123", "confirm_monthly_charge": True}).status_code == 422
    assert twilio.bought == []


def test_status_warns_when_the_saved_number_is_not_in_the_twilio_account(client, twilio, tenant):
    tenant.sms_from_number = "+16025550100"  # not in the fake account
    assert client.get("/api/sms").json()["number_in_account"] is False
    tenant.sms_from_number = "+16025550111"
    assert client.get("/api/sms").json()["number_in_account"] is True


def test_sms_endpoints_say_so_when_twilio_is_off(client):
    assert client.get("/api/sms").json()["mode"] == "mock"
    assert client.get("/api/sms/numbers").status_code == 409


# ---------------- email ----------------

def test_email_settings_validate_and_save(client, tenant):
    bad = client.put("/api/email", json={"from_name": "Radiance", "from_email": "not-an-email", "postal_address": "123 Main St, Phoenix AZ"})
    assert bad.status_code == 422
    ok = client.put("/api/email", json={"from_name": "Radiance", "from_email": "hello@clinic.example.com",
                                        "postal_address": "123 Main St, Phoenix AZ 85001"})
    assert ok.status_code == 200 and ok.json()["from_email"] == "hello@clinic.example.com"
    assert email_config.email_settings(tenant)["postal_address"].startswith("123 Main St")


def test_unverified_domain_is_rejected(client, monkeypatch):
    monkeypatch.setattr(email_config, "live", lambda: True)
    monkeypatch.setattr(email_config, "verified_domains", lambda: [{"domain": "good.example.com", "valid": True}])
    monkeypatch.setattr(email_config, "verified_senders", lambda: [])
    body = {"from_name": "R", "from_email": "hi@evil.example.org", "postal_address": "123 Main St, Phoenix AZ 85001"}
    assert client.put("/api/email", json=body).status_code == 400
    body["from_email"] = "hi@news.good.example.com"  # a sub-domain of a verified domain is fine
    assert client.put("/api/email", json=body).status_code == 200


def test_email_is_blocked_without_postal_address_and_uses_clinic_sender(db, tenant, make_patient, monkeypatch):
    sent = []

    class Spy:
        name = "spy"

        def send(self, to, subject, body, from_name, from_email=None):
            sent.append((from_name, from_email, body))
            return "id-1"

    monkeypatch.setattr(email_config, "live", lambda: True)
    monkeypatch.setattr("app.modules.outreach.service.get_email_provider", lambda: Spy())

    p = make_patient()
    a = actions.create_action(db, p, "reactivation", channel="email", source="manual")
    actions.apply_draft(db, a, action_text="x", body=None, subject=None, call_script=None, sentiment=None,
                        channel=None, model="t", fallback=False)
    approve(db, tenant.id, a.id, "staff@example.com", body="Hello Ana", subject="Hi")
    from datetime import datetime, timezone
    noon = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)
    assert outreach.send_action(db, a.id, noon) == "blocked:email_not_configured"  # CAN-SPAM: no postal address
    assert sent == []

    tenant.settings = {"email_from_name": "Radiance", "email_from_address": "hello@clinic.example.com",
                       "email_postal_address": "123 Main St, Phoenix AZ 85001"}
    b = actions.create_action(db, make_patient(), "recall", channel="email", source="manual")
    actions.apply_draft(db, b, action_text="x", body=None, subject=None, call_script=None, sentiment=None,
                        channel=None, model="t", fallback=False)
    approve(db, tenant.id, b.id, "staff@example.com", body="Hello Bo", subject="Hi")
    assert outreach.send_action(db, b.id, noon) == "sent"
    assert sent[0][:2] == ("Radiance", "hello@clinic.example.com") and "123 Main St" in sent[0][2]


def test_test_email_goes_only_to_the_signed_in_owner(client, tenant, monkeypatch):
    sent = []
    monkeypatch.setattr("app.modules.outreach.router.send_test_email", lambda t, to: sent.append(to) or "mock")
    r = client.post("/api/email/test")
    assert r.status_code == 200 and len(sent) == 1 and sent[0] == r.json()["sent_to"]


# ---------------- test text ----------------

def test_test_text_needs_a_sending_number_then_remembers_the_phone(client, tenant, monkeypatch):
    sent = []
    monkeypatch.setattr("app.modules.outreach.service.get_sms_provider",
                        lambda: SimpleNamespace(name="spy", send=lambda to, body, frm: sent.append((to, frm)) or "id"))
    tenant.sms_from_number = None
    assert client.post("/api/sms/test", json={"to": "+16025550123"}).status_code == 409  # no sending number yet
    tenant.sms_from_number = "+16025550111"

    assert client.post("/api/sms/test", json={}).status_code == 400  # no number typed, none saved
    assert client.post("/api/sms/test", json={"to": "6025550123"}).status_code == 400  # not international format
    assert sent == []

    r = client.post("/api/sms/test", json={"to": "+16025550123"})
    assert r.status_code == 200 and sent == [("+16025550123", "+16025550111")]
    assert client.get("/api/sms").json()["test_number"] == "+16025550123"

    assert client.post("/api/sms/test", json={}).status_code == 200  # empty: the saved number is used
    assert sent[-1][0] == "+16025550123"


def test_test_text_shows_a_clear_error_when_twilio_refuses(client, tenant, monkeypatch):
    from app.modules.outreach.providers import ProviderError

    def refuse(to, body, frm):
        raise ProviderError("Twilio 21608", permanent=True)

    monkeypatch.setattr("app.modules.outreach.service.get_sms_provider", lambda: SimpleNamespace(name="spy", send=refuse))
    tenant.sms_from_number = "+16025550111"
    r = client.post("/api/sms/test", json={"to": "+16025550123"})
    assert r.status_code == 502 and "21608" in r.json()["detail"]
    assert client.get("/api/sms").json()["test_number"] is None  # a failed test is not saved


def test_twilio_gets_a_status_callback_only_when_the_address_is_public(monkeypatch):
    from app.core.config import get_settings
    from app.modules.outreach import providers

    made = []
    fake_client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: made.append(kw) or SimpleNamespace(sid="SM1")))
    monkeypatch.setattr("twilio.rest.Client", lambda *a, **k: fake_client)
    for base, expect in (("http://localhost:8000", False), ("https://api.example.com/", True)):
        monkeypatch.setattr(get_settings(), "public_base_url", base)
        providers.TwilioSms().send("+16025550123", "hi", "+16025550111")
        assert ("status_callback" in made[-1]) is expect
    assert made[-1]["status_callback"] == "https://api.example.com/webhooks/twilio/status"


# ---------------- release a number ----------------

def test_release_needs_confirmation_and_only_touches_clinic_numbers(client, twilio, tenant, db):
    tenant.sms_from_number = "+16025550111"  # "retention: pool"
    assert client.get("/api/sms").json()["number_releasable"] is True
    assert client.post("/api/sms/release", json={}).status_code == 400
    assert twilio.released == []

    r = client.post("/api/sms/release", json={"confirm_release": True})
    assert r.status_code == 200 and twilio.released == ["+16025550111"] and tenant.sms_from_number is None
    assert client.post("/api/sms/release", json={"confirm_release": True}).status_code == 409  # nothing left to release


def test_a_number_not_named_for_clinics_is_never_released(client, twilio, tenant):
    tenant.sms_from_number = "+16025550999"  # "Main office line"
    assert client.get("/api/sms").json()["number_releasable"] is False
    r = client.post("/api/sms/release", json={"confirm_release": True})
    assert r.status_code == 400 and twilio.released == [] and tenant.sms_from_number == "+16025550999"


# ---------------- auto-reply switch ----------------

def test_auto_reply_cannot_be_turned_on_while_patient_texts_stay_away_from_the_ai(client, tenant):
    assert client.get("/api/sms").json()["auto_reply_available"] is False
    r = client.put("/api/sms/auto-reply", json={"enabled": True})
    assert r.status_code == 409 and "never sent to an AI" in r.json()["detail"]
    tenant.settings = {"sms_auto_reply": True}  # turned on before the rule existed: it stops working
    assert client.get("/api/sms").json()["auto_reply"] is False


def test_auto_reply_is_off_by_default_and_only_the_owner_changes_it(client, tenant, db, patient_ai):
    assert client.get("/api/sms").json()["auto_reply"] is False
    assert client.put("/api/sms/auto-reply", json={"enabled": True}).json() == {"auto_reply": True}
    assert client.get("/api/sms").json()["auto_reply"] is True
    assert client.put("/api/sms/auto-reply", json={"enabled": False}).json() == {"auto_reply": False}
    from sqlalchemy import select

    from app.modules.audit import AuditEvent

    events = [e.summary for e in db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant.id))]
    assert any("turned SMS auto-reply on" in e for e in events) and any("turned SMS auto-reply off" in e for e in events)


# ---------------- incoming webhook on the number ----------------

def _recording_twilio(monkeypatch, public_base_url, messaging_service=""):
    from app.core.config import get_settings

    calls = {}
    numbers_api = lambda sid: SimpleNamespace(update=lambda **kw: calls.update(kw) or SimpleNamespace(sid=sid, phone_number="+16025551234"))  # noqa: E731
    fake = SimpleNamespace(incoming_phone_numbers=numbers_api)
    monkeypatch.setattr(numbers, "enabled", lambda: True)
    monkeypatch.setattr(numbers, "_client", lambda: fake)
    monkeypatch.setattr(get_settings(), "public_base_url", public_base_url)
    monkeypatch.setattr(get_settings(), "twilio_messaging_service_sid", messaging_service)
    return calls


def test_a_number_the_app_takes_or_buys_gets_the_incoming_webhook(monkeypatch):
    calls = _recording_twilio(monkeypatch, "https://api.example.com/")
    result = numbers._prepare("PN" + "a" * 32, "Test Clinic")
    assert calls["sms_url"] == "https://api.example.com/webhooks/twilio/sms" and calls["sms_method"] == "POST"
    assert result["webhook"] is True


def test_no_webhook_is_set_without_a_public_https_address(monkeypatch):
    calls = _recording_twilio(monkeypatch, "http://localhost:8000")
    result = numbers._prepare("PN" + "a" * 32, "Test Clinic")
    assert "sms_url" not in calls and result["webhook"] is False


# ---------------- how sending works page ----------------

def test_sending_rules_show_the_numbers_the_send_code_uses(client, tenant, db):
    from app.modules.outreach.service import AUTO_REPLIES_PER_DAY, QUIET_END, QUIET_START
    from app.modules.tenancy import merge_settings

    r = client.get("/api/sending-rules").json()
    assert r["timezone"] == "America/Phoenix"
    assert r["quiet_hours"] == {"start": QUIET_START, "end": QUIET_END, "off": False}
    assert r["auto_reply"] is False and r["auto_replies_per_day"] == AUTO_REPLIES_PER_DAY
    assert r["sms_footer"] == "Reply STOP to opt out."

    merge_settings(db, tenant, {"max_messages_per_patient_per_7d": 3, "quiet_hours_off": True, "demo_mode": True,
                                "demo_phone": "+16025550100"})
    r = client.get("/api/sending-rules").json()
    assert r["weekly_limit"] == 3 and r["quiet_hours"]["off"] is True
    assert r["demo"] == {"enabled": True, "has_phone": True, "has_email": False}
    assert "+16025550100" not in str(r)  # the page needs only yes / no, not the contact itself
