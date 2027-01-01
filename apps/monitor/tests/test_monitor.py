import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core import events as app_events
from app.modules.outreach.models import Message
from monitor import checks, ingest, notify, rules
from monitor.config import Settings, get_settings
from monitor.db import Alert, Event, Sample

NOW = datetime.now(timezone.utc)
MACHINE = {"x-monitor-token": "t"}


def envelope(entry: dict, message_id: str | None = None) -> dict:
    return {"message": {"data": base64.b64encode(json.dumps(entry).encode()).decode(), "messageId": message_id or uuid.uuid4().hex}}


def app_entry(name: str, **fields) -> dict:
    """An event exactly as apps/api writes it, wrapped as Cloud Logging wraps it."""
    line = app_events.build(name, **fields)
    return {"jsonPayload": line, "severity": line["severity"], "insertId": uuid.uuid4().hex, "timestamp": NOW.isoformat(),
            "resource": {"type": "cloud_run_revision", "labels": {"service_name": "retention-dev-worker"}}}


def failed_text(db, clinic, n: int):
    tenant, patient = clinic
    db.add_all(Message(tenant_id=tenant.id, patient_id=patient.id, channel="sms", direction="out", body="Hi Zelda",
                       provider="mock", status="failed", created_at=NOW) for _ in range(n))
    db.commit()


def open_alerts(db) -> list[Alert]:
    db.expire_all()
    return list(db.scalars(select(Alert).where(Alert.resolved_at.is_(None))))


# ---------- what the app may put in an event ----------

def test_app_events_never_carry_free_text():
    twilio = app_events.build("send_failed", error=Exception("Twilio 21211"), channel="sms")
    assert twilio["error_code"] == "Twilio:21211"
    other = app_events.build("send_failed", error=ValueError("The number +16025550000 is not valid"))
    assert other["error_code"] == "ValueError"
    assert "error_code" not in app_events.build("delivery_failed", error="550 zelda@example.com bounced")


def test_entry_values_that_look_like_personal_data_are_dropped():
    entry = app_entry("send_failed")
    entry["jsonPayload"].update(ref="+1 602 555 0000", error_code="zelda@example.com", tenant_id="Zelda", channel="x" * 40)
    event = ingest.to_event(entry, "m1")
    assert (event["ref"], event["error_code"], event["tenant_id"], event["channel"]) == (None, None, None, None)


def test_platform_entries_keep_only_service_and_status():
    request = {"insertId": "a", "httpRequest": {"status": 503, "requestUrl": "https://x/api/patients/123?name=Zelda"},
               "resource": {"labels": {"service_name": "retention-dev-api"}}}
    event = ingest.to_event(request, "m")
    assert (event["name"], event["error_code"], event["service"]) == ("http_5xx", "503", "retention-dev-api")
    crash = {"insertId": "b", "logName": "projects/p/logs/run.googleapis.com%2Fvarlog%2Fsystem", "textPayload": "boom Zelda"}
    assert ingest.to_event(crash, "m")["name"] == "container_error"
    assert "Zelda" not in str(ingest.to_event(crash, "m"))
    assert ingest.to_event({"insertId": "c", "textPayload": "hello"}, "m") is None


# ---------- /events ----------

def test_events_needs_the_token(client):
    assert client.post("/events", json=envelope(app_entry("send_retry"))).status_code == 403
    assert client.post("/check", headers={"x-monitor-token": "wrong"}).status_code == 403


def test_event_is_saved_once(client, db):
    body = envelope(app_entry("send_failed", channel="sms"))
    assert client.post("/events", json=body, headers=MACHINE).json() == {"result": "saved"}
    assert client.post("/events", json=body, headers=MACHINE).json() == {"result": "duplicate"}
    assert len(db.scalars(select(Event)).all()) == 1


def test_bad_messages_are_acknowledged_not_retried(client):
    for body in ({}, {"message": {"data": "not base64!"}}, {"message": {"data": base64.b64encode(b"[1]").decode()}}):
        response = client.post("/events", json=body, headers=MACHINE)
        assert response.status_code == 200 and response.json() == {"result": "unreadable"}


def test_a_serious_event_alerts_at_once(client, db, clinic, slack):
    failed_text(db, clinic, 6)  # threshold is "more than 5"
    client.post("/events", json=envelope(app_entry("send_failed", channel="sms", tenant_id=clinic[0].id)), headers=MACHINE)
    [alert] = open_alerts(db)
    assert (alert.rule_key, alert.scope_label, alert.detail) == ("sms_failures", "Radiance", "Failed texts in 15 minutes: 6")
    assert len(slack) == 1 and "Radiance" in slack[0] and "Zelda" not in slack[0]


# ---------- alert life ----------

@pytest.mark.parametrize("rule, event", [
    ("send_retries", "send_retry"), ("ai_failures", "ai_failed"), ("sync_failed", "sync_failed"),
    ("webhook_errors", "webhook_rejected"), ("app_errors", "unhandled_error"),
    ("whatsapp_templates", "whatsapp_template_failed"), ("whatsapp_templates", "whatsapp_template_stopped"),
    ("send_unconfirmed", "send_unconfirmed"),
])
def test_every_counting_rule_alerts_from_its_events(client, db, clinic, slack, rule, event):
    for _ in range(rules.RULES[rule].threshold + 1):
        entry = app_entry(event, tenant_id=clinic[0].id)
        assert client.post("/events", json=envelope(entry), headers=MACHINE).json() == {"result": "saved"}
    [alert] = open_alerts(db)
    assert alert.rule_key == rule and len(slack) == 1


def test_one_message_at_the_start_and_one_at_the_end(db, clinic, slack):
    failed_text(db, clinic, 6)
    for _ in range(3):  # three checks while the problem lasts
        rules.evaluate(db, NOW)
        notify.send_pending(db, NOW)
        db.commit()
    assert len(slack) == 1
    later = NOW + timedelta(minutes=20)  # the failures leave the window
    for _ in range(2):
        rules.evaluate(db, later)
        notify.send_pending(db, later)
        db.commit()
    assert len(slack) == 2 and slack[1].startswith("RESOLVED")
    assert open_alerts(db) == []


def test_below_the_threshold_is_quiet(db, clinic):
    failed_text(db, clinic, 5)
    rules.evaluate(db, NOW)
    assert open_alerts(db) == []


def test_failed_slack_is_retried(db, clinic, monkeypatch, slack):
    calls = []

    def flaky(message):
        calls.append(message)
        if len(calls) == 1:
            raise RuntimeError("down")

    monkeypatch.setattr(notify, "send_slack", flaky)
    failed_text(db, clinic, 6)
    rules.evaluate(db, NOW)
    notify.send_pending(db, NOW)
    [alert] = open_alerts(db)
    assert alert.notify_error == "slack: RuntimeError" and not alert.open_done
    db.commit()
    notify.send_pending(db, NOW)
    notify.send_pending(db, NOW)
    assert len(calls) == 2


def test_turning_a_rule_off_closes_its_alert_without_a_message(db, clinic, slack):
    failed_text(db, clinic, 6)
    rules.evaluate(db, NOW)
    notify.send_pending(db, NOW)
    rules.settings_for(db)["sms_failures"].enabled = False
    rules.evaluate(db, NOW)
    notify.send_pending(db, NOW)
    db.commit()
    assert open_alerts(db) == [] and len(slack) == 1


def test_service_down_after_three_failed_checks(db):
    for i in range(2):
        db.add(Sample(ts=NOW - timedelta(minutes=i), name="health:api", value=0))
    rules.evaluate(db, NOW, only=["api_down"])
    assert open_alerts(db) == []
    db.add(Sample(ts=NOW - timedelta(minutes=2), name="health:api", value=0))
    rules.evaluate(db, NOW, only=["api_down"])
    assert [a.rule_key for a in open_alerts(db)] == ["api_down"]
    db.add(Sample(ts=NOW + timedelta(seconds=30), name="health:api", value=1))
    rules.evaluate(db, NOW + timedelta(minutes=1), only=["api_down"])
    assert open_alerts(db) == []


def test_job_failed_then_missed(db):
    def finished(ok: bool, hours_ago: int):
        db.add(Event(id=uuid.uuid4().hex, ts=NOW - timedelta(hours=hours_ago), name="job_finished", severity="INFO",
                     service="x", job="rules", ok=ok))
        db.flush()

    rules.evaluate(db, NOW)  # never seen: a new install has nothing to miss
    assert open_alerts(db) == []
    finished(True, 30)
    rules.evaluate(db, NOW)
    assert [(a.rule_key, a.scope) for a in open_alerts(db)] == [("job_missed", "rules")]
    finished(False, 1)
    rules.evaluate(db, NOW)
    assert sorted(a.rule_key for a in open_alerts(db)) == ["job_failed", "job_missed"]
    finished(True, 0)
    rules.evaluate(db, NOW)
    assert open_alerts(db) == []


def test_late_sends_ignore_messages_held_for_later(db, clinic):
    from app.modules.actions.models import Action, Outbox

    tenant, patient = clinic
    held = Action(tenant_id=tenant.id, patient_id=patient.id, kind="recall", channel="sms", status="approved",
                  approved_at=NOW - timedelta(hours=5))
    db.add(held)
    db.flush()
    db.add(Outbox(tenant_id=tenant.id, action_id=held.id, run_at=NOW + timedelta(hours=3)))  # quiet hours
    db.flush()
    rules.evaluate(db, NOW, only=["late_sends"])
    assert open_alerts(db) == []
    db.add(Action(tenant_id=tenant.id, patient_id=patient.id, kind="reactivation", channel="email", status="approved",
                  approved_at=NOW - timedelta(minutes=30)))
    db.flush()
    rules.evaluate(db, NOW, only=["late_sends"])
    assert [a.detail for a in open_alerts(db)] == ["Approved messages waiting more than 15 minutes: 1"]


# ---------- WhatsApp and cells ----------

def test_whatsapp_is_watched_like_the_other_channels(client, db, clinic):
    from app.modules.actions.models import Action

    tenant, patient = clinic
    db.add(Action(tenant_id=tenant.id, patient_id=patient.id, kind="recall", channel="whatsapp", status="approved",
                  approved_at=NOW - timedelta(minutes=30)))
    db.add_all(Message(tenant_id=tenant.id, patient_id=patient.id, channel="whatsapp", direction="out", body="Hi Zelda",
                       provider="mock", status="failed", created_at=NOW) for _ in range(6))
    db.commit()
    rules.evaluate(db, NOW, only=["late_sends", "whatsapp_failures", "sms_failures"])
    db.commit()
    assert sorted(a.rule_key for a in open_alerts(db)) == ["late_sends", "whatsapp_failures"]
    client.post("/api/auth/dev-login", json={"email": "team@example.com"})
    assert client.get("/api/overview").json()["messages"]["channels"]["whatsapp"]["failed"] == 6


@pytest.mark.parametrize("status, expired, broken", [
    ("needs_reconnect", False, True), ("needs_attention", False, True), ("connected", True, True),
    ("connected", False, False), ("connecting", False, False), ("disconnected", False, False),
])
def test_whatsapp_connection_alert_follows_the_account(db, clinic, status, expired, broken):
    from app.modules.whatsapp_connect.models import WhatsAppAccount

    account = WhatsAppAccount(tenant_id=clinic[0].id, waba_id="1", phone_number_id="2", status=status,
                              token_expires_at=NOW - timedelta(days=1) if expired else None)
    db.add(account)
    db.flush()
    rules.evaluate(db, NOW, only=["whatsapp_down"])
    assert [a.scope_label for a in open_alerts(db)] == (["Radiance"] if broken else [])
    account.status, account.token_expires_at = "connected", None  # connected again
    db.flush()
    rules.evaluate(db, NOW, only=["whatsapp_down"])
    assert open_alerts(db) == []


@pytest.mark.parametrize("status, error, text", [
    ("needs_reconnect", "access_removed", "The clinic must connect WhatsApp again"),
    ("needs_attention", "account_restricted", "Meta restricted the account"),
    ("needs_attention", "pin_required", "The two-step PIN is needed to finish the connection"),
    ("needs_attention", "register_failed", "The connection to Meta is not finished (register_failed)"),
    ("needs_attention", "webhook_failed", "Meta did not confirm that messages come to this site"),
    ("needs_attention", "webhook_elsewhere", "Meta sends this account's messages to another site"),
    ("needs_attention", "webhook_retry", "Meta is not answering. The app tries again by itself"),
    ("needs_attention", None, "The connection to Meta is not finished (no code)"),
])
def test_whatsapp_alert_says_what_is_wrong(db, clinic, status, error, text):
    from app.modules.whatsapp_connect.models import WhatsAppAccount

    db.add(WhatsAppAccount(tenant_id=clinic[0].id, waba_id="1", phone_number_id="2", status=status, last_error=error))
    db.flush()
    rules.evaluate(db, NOW, only=["whatsapp_down"])
    assert [a.detail for a in open_alerts(db)] == [text]


def test_alerts_name_the_cell(db, clinic, slack, monkeypatch):
    monkeypatch.setattr(get_settings(), "cell", "prod-eu")
    failed_text(db, clinic, 6)
    rules.evaluate(db, NOW)
    notify.send_pending(db, NOW)
    assert slack[0].startswith("[prod-eu] CRITICAL: SMS sending is failing")
    monkeypatch.setattr(checks, "_database_ok", lambda: False)
    for _ in range(3):
        checks.run_check()
    assert slack[-1].startswith("[prod-eu] CRITICAL: Database is down")


# ---------- the check ----------

def test_check_records_health_and_queue(db, clinic, monkeypatch):
    monkeypatch.setattr(get_settings(), "api_url", "http://api")
    monkeypatch.setattr(checks, "ping", lambda name, base: (False, 12.0))
    monkeypatch.setattr(checks, "queue_depth", lambda queue, now: 250.0)
    for i in range(3):
        result = checks.run_check(NOW - timedelta(minutes=2 - i))
    assert result["ok"]
    db.expire_all()
    assert sorted(a.rule_key for a in open_alerts(db)) == ["api_down", "queue_depth"]


def test_database_down_alerts_once_and_recovers(monkeypatch, clean, slack):
    monkeypatch.setattr(checks, "_database_ok", lambda: False)
    for _ in range(5):
        assert checks.run_check() == {"ok": False, "database": False}
    assert len(slack) == 1 and "Database is down" in slack[0]
    checks.database_recovered()
    assert len(slack) == 2 and slack[1].startswith("RESOLVED")


# ---------- sign-in and pages ----------

def test_dashboard_needs_an_allowed_person(client, monkeypatch):
    assert client.get("/api/overview").status_code == 401
    assert client.post("/api/auth/dev-login", json={"email": "stranger@example.com"}).status_code == 403
    assert client.post("/api/auth/dev-login", json={"email": "team@example.com"}).status_code == 200
    assert client.get("/api/overview").status_code == 200
    monkeypatch.setattr(get_settings(), "allowed_emails", "")  # access removed: the cookie stops working
    assert client.get("/api/overview").status_code == 401


def test_overview_logs_and_rules_show_no_patient_data(client, db, clinic):
    tenant, _ = clinic
    failed_text(db, clinic, 2)
    client.post("/events", json=envelope(app_entry("send_failed", channel="sms", tenant_id=tenant.id)), headers=MACHINE)
    client.post("/api/auth/dev-login", json={"email": "team@example.com"})
    for range_key in ("24h", "7d", "30d"):
        data = client.get(f"/api/overview?range={range_key}&clinic={tenant.id}").json()
        assert data["messages"]["channels"]["sms"]["failed"] == 2
        assert sum(p["failed"] for p in data["series"]) == 2
        assert data["clinic_rows"][0]["name"] == "Radiance"
    logs = client.get("/api/logs?name=send_failed").json()
    assert logs["total"] == 1 and logs["events"][0]["clinic"] == "Radiance"
    everything = json.dumps([data, logs, client.get("/api/alerts").json()])
    for secret in ("Zelda", "Secretname", "+16025550000", "zelda@example.com"):
        assert secret not in everything


def test_rule_change_is_checked_and_recorded(client, db):
    client.post("/api/auth/dev-login", json={"email": "team@example.com"})
    body = {"threshold": 9, "window_minutes": 20, "enabled": True, "slack": True, "email": False}
    assert client.put("/api/rules/sms_failures", json=body).status_code == 200
    rule = next(r for r in client.get("/api/alerts").json()["rules"] if r["key"] == "sms_failures")
    assert (rule["threshold"], rule["window_minutes"], rule["updated_by"]) == (9, 20, "team@example.com")
    assert client.put("/api/rules/sms_failures", json={**body, "window_minutes": None}).status_code == 422
    assert client.put("/api/rules/api_down", json={**body, "threshold": 0}).status_code == 422
    assert client.put("/api/rules/nothing", json=body).status_code == 404
    assert client.put("/api/rules/sms_failures", json=body, headers={"origin": "https://evil.example"}).status_code == 403


def test_refuses_to_start_in_the_cloud_with_dev_settings():
    try:
        Settings(env="dev", auth_mode="dev").check_safe()
    except RuntimeError as exc:
        assert "AUTH_MODE" in str(exc)
    else:
        raise AssertionError("should not start")


def test_emails_added_on_the_dashboard_get_the_alerts(client, db, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "sendgrid_api_key", "key")
    monkeypatch.setattr(s, "sendgrid_from_email", "from@example.com")
    monkeypatch.setattr(s, "alert_emails", "fixed@example.com")
    monkeypatch.setattr(notify, "_saved", [])
    sent = []
    monkeypatch.setattr(notify, "send_email", lambda subject, message: sent.append(notify.recipients()))

    assert client.post("/api/recipients", json={"email": "a@example.com"}).status_code == 401
    client.post("/api/auth/dev-login", json={"email": "team@example.com"})
    assert client.post("/api/recipients", json={"email": "not-an-address"}).status_code == 422
    for _ in range(2):  # adding twice keeps one
        assert client.post("/api/recipients", json={"email": "New@Example.com"}).status_code == 200
    people = client.get("/api/alerts").json()["recipients"]
    assert [(p["email"], p["fixed"]) for p in people] == [("fixed@example.com", True), ("new@example.com", False)]

    assert client.post("/api/test-alert").json() == {"sent": ["email"], "errors": []}
    assert sent == [["fixed@example.com", "new@example.com"]]

    assert client.post("/api/recipients/remove", json={"email": "fixed@example.com"}).status_code == 404
    assert client.post("/api/recipients/remove", json={"email": "new@example.com"}).status_code == 200
    assert [p["email"] for p in client.get("/api/alerts").json()["recipients"]] == ["fixed@example.com"]


def test_two_step_sign_in_gives_a_session_only_after_the_code(client, monkeypatch):
    from monitor import auth, mfa
    from monitor.config import get_settings

    monkeypatch.setattr(get_settings(), "mfa_required", True)
    monkeypatch.setattr(get_settings(), "identity_api_key", "k")
    monkeypatch.setattr(auth, "google_email", lambda credential: "team@example.com")
    monkeypatch.setattr(mfa, "_call", lambda path, body: {"mfaPendingCredential": "p", "mfaInfo": [{"mfaEnrollmentId": "f"}]})
    client.cookies.clear()
    step = client.post("/api/auth/google", json={"credential": "x"}).json()["mfa"]
    assert step["step"] == "code" and client.get("/api/me").status_code == 401
    assert client.post("/api/auth/mfa", json={"ticket": step["ticket"], "code": "123456"}).status_code == 200
    assert client.get("/api/me").status_code == 200
