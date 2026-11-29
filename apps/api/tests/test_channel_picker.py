"""Text / Email / Call picker on Today cards: every channel has an AI draft, consent decides what is offered."""

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.security import Principal, current_principal, require_owner
from app.main import create_app
from app.modules import actions, ai_agent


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


def _drafted(db, patient, channel="sms"):
    a = actions.create_action(db, patient, "reactivation", priority=85, context="Away 200 days", channel=channel)
    ai_agent.analyze_action(db, a.id, final_attempt=True)  # AI is off in tests: template drafts
    return a


def test_every_channel_gets_a_draft(db, make_patient):
    a = _drafted(db, make_patient())
    assert a.status == "awaiting_approval" and set(a.drafts) == {"sms", "email", "call"}
    assert a.drafts["email"]["subject"] and a.drafts["call"]["script"]
    assert a.draft_body == a.drafts["sms"]["body"]


def test_switching_uses_the_stored_draft(db, tenant, make_patient):
    a = _drafted(db, make_patient())
    actions.switch_channel(db, tenant.id, a.id, "email", "o@example.com")
    assert a.channel == "email" and a.draft_subject == a.drafts["email"]["subject"]
    assert a.action_text == "Reactivation by email"
    actions.switch_channel(db, tenant.id, a.id, "call", "o@example.com")
    assert a.channel == "call" and a.call_script == a.drafts["call"]["script"] and a.draft_subject is None


def test_consent_decides_what_is_offered(db, tenant, make_patient):
    p = make_patient(sms_opt_in=False, email=None)
    opts = {o["key"]: o for o in actions.channel_options(p)}
    assert opts["sms"]["reason"] == "No text-message consent" and opts["email"]["reason"] == "No email consent" \
        or opts["email"]["reason"] == "No email address"
    assert opts["call"]["available"]
    a = _drafted(db, p, channel="call")
    with pytest.raises(actions.ActionError, match="consent"):
        actions.switch_channel(db, tenant.id, a.id, "sms", "o@example.com")


def test_api_switch_and_rewrite(client, db, make_patient):
    a = _drafted(db, make_patient())
    r = client.post(f"/api/actions/{a.id}/channel", json={"channel": "email"})
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["channel"] == "email" and card["subject"]
    assert [c["key"] for c in card["channels"]] == ["sms", "email", "call"]
    r = client.post(f"/api/actions/{a.id}/rewrite")
    assert r.status_code == 200 and r.json()["channel"] == "email" and r.json()["rewrite"] == "fallback"
    assert client.post(f"/api/actions/{a.id}/channel", json={"channel": "fax"}).status_code == 422


def test_older_card_without_drafts_gets_one_on_switch(client, db, make_patient):
    a = _drafted(db, make_patient())
    a.drafts = {}  # written before drafts were stored
    db.flush()
    r = client.post(f"/api/actions/{a.id}/channel", json={"channel": "call"})
    assert r.status_code == 200 and r.json()["channel"] == "call" and r.json()["call_script"]


def test_approve_after_switching_to_email(client, db, make_patient):
    a = _drafted(db, make_patient())
    client.post(f"/api/actions/{a.id}/channel", json={"channel": "email"})
    assert client.post(f"/api/actions/{a.id}/approve").status_code == 200
    db.refresh(a)
    assert a.status in ("approved", "sent", "blocked") and a.channel == "email"


# ---------- bulk Text / Email ----------

def test_bulk_text_sends_to_consenting_patients_and_skips_the_rest(client, db, tenant, make_patient):
    yes = [_drafted(db, make_patient(), channel="email") for _ in range(2)]  # switched to text by the bulk send
    no = _drafted(db, make_patient(sms_opt_in=False), channel="email")
    today = client.get("/api/today?view=awaiting").json()
    assert today["bulk"]["total"] == 3 and today["bulk"]["sms"] == 2 and today["bulk"]["email"] == 3
    r = client.post("/api/actions/bulk-send", json={"channel": "sms"})
    assert r.status_code == 200, r.text
    assert r.json()["sent"] == 2 and r.json()["skipped"] == [{"reason": "No text-message consent", "count": 1}]
    for a in yes:
        db.refresh(a)
        assert a.channel == "sms" and a.status != "awaiting_approval"
    db.refresh(no)
    assert no.status == "awaiting_approval" and no.channel == "email"  # stays on the list


def test_bulk_email_only_for_ticked_cards(client, db, make_patient):
    a, b = _drafted(db, make_patient()), _drafted(db, make_patient())
    r = client.post("/api/actions/bulk-send", json={"channel": "email", "ids": [str(a.id)]})
    assert r.json()["sent"] == 1
    db.refresh(a)
    db.refresh(b)
    assert a.channel == "email" and a.status != "awaiting_approval" and b.status == "awaiting_approval"
    assert client.post("/api/actions/bulk-send", json={"channel": "call"}).status_code == 422


def test_bulk_email_blocked_until_postal_address(client, monkeypatch, db, make_patient):
    from app.modules.outreach import email_config

    _drafted(db, make_patient())
    monkeypatch.setattr(email_config, "live", lambda: True)
    r = client.post("/api/actions/bulk-send", json={"channel": "email"})
    assert r.status_code == 409 and "postal address" in r.json()["detail"]
    assert client.get("/api/today").json()["bulk"]["email_problem"]


# ---------- one card, several channels ----------

def test_card_sends_text_and_email_and_adds_a_call_task(client, db, tenant, make_patient):
    from sqlalchemy import select

    a = _drafted(db, make_patient())
    r = client.post(f"/api/actions/{a.id}/channels", json={"channels": ["email", "sms", "call"]})
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["selected"] == ["sms", "email", "call"] and card["channel"] == "sms"
    assert [p["channel"] for p in card["previews"]] == ["sms", "email", "call"]
    assert card["previews"][1]["subject"] and card["previews"][2]["script"]
    assert card["action"] == "Reactivation by text message + email + phone call"

    r = client.post(f"/api/actions/{a.id}/approve")
    assert r.status_code == 200 and r.json()["sent"] == ["sms", "email"] and r.json()["call_task"]
    rows = list(db.scalars(select(actions.Action).where(actions.Action.patient_id == a.patient_id)))
    by = {x.channel: x for x in rows}
    assert set(by) == {"sms", "email", "call"}
    assert by["email"].status != "awaiting_approval" and by["email"].draft_subject  # linked copy, sent
    assert by["call"].status == "awaiting_approval" and by["call"].call_script  # call task for staff


def test_cannot_tick_a_channel_without_consent(client, db, make_patient):
    a = _drafted(db, make_patient(email_opt_in=False))
    r = client.post(f"/api/actions/{a.id}/channels", json={"channels": ["sms", "email"]})
    assert r.status_code == 409 and r.json()["detail"] == "No email consent"


def test_call_only_card_is_not_sent(client, db, make_patient):
    a = _drafted(db, make_patient())
    client.post(f"/api/actions/{a.id}/channels", json={"channels": ["call"]})
    assert client.post(f"/api/actions/{a.id}/approve").status_code == 409
    assert client.post(f"/api/actions/{a.id}/called", json={"outcome": "reached"}).status_code == 200


def test_bulk_both_sends_every_allowed_channel(client, db, make_patient):
    both = _drafted(db, make_patient())
    text_only = _drafted(db, make_patient(email_opt_in=False))
    none = _drafted(db, make_patient(sms_opt_in=False, email_opt_in=False), channel="call")
    assert client.get("/api/today").json()["bulk"]["both"] == 2
    r = client.post("/api/actions/bulk-send", json={"channel": "both"}).json()
    assert r["sent"] == 2 and r["messages"] == 3
    assert r["skipped"] == [{"reason": "No text or email consent", "count": 1}]
    db.refresh(none)
    assert none.status == "awaiting_approval"
    assert both.status != "awaiting_approval" and text_only.status != "awaiting_approval"
