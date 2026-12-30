"""The quiet-hours switch in production, the medicine-name warning, and "Pause all messages"."""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_db
from app.core.message_rules import MedicineNamed
from app.main import create_app
from app.modules import actions, ai_agent, outreach, tenancy
from app.modules.audit.models import AuditEvent


@pytest.fixture
def day(monkeypatch):
    """Staff texts are refused at night. These tests are not about that."""
    from app.modules.outreach import service

    monkeypatch.setattr(service, "_quiet_until", lambda tenant, now: None)


@pytest.fixture
def signed_in(db, tenant, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db

    def _as(role):
        email = next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner").email
        if role != "owner":
            email = f"{role}@example.com"
            tenancy.add_user(db, tenant.id, email, "", "staff")
        c = TestClient(app)
        assert c.post("/api/auth/dev-login", json={"email": email}).status_code == 200
        return c

    return _as


@pytest.mark.parametrize("env,works", [("local", True), ("dev", True), ("prod", False)])
def test_the_quiet_hours_switch_does_nothing_in_production(db, tenant, monkeypatch, env, works):
    tenant.settings = {"quiet_hours_off": True}
    monkeypatch.setattr(get_settings(), "env", env)
    assert tenancy.quiet_hours_off(tenant) is works
    assert tenancy.read_settings(tenant)["quiet_hours_switch"] is works


def test_a_staff_text_with_a_medicine_asks_first(db, tenant, make_patient, day):
    p = make_patient()
    with pytest.raises(MedicineNamed):
        outreach.send_staff_text(db, tenant.id, p.id, "Yes, Botox on Friday works", "desk@example.com")
    msg = outreach.send_staff_text(db, tenant.id, p.id, "Yes, Botox on Friday works", "desk@example.com",
                                   confirm_medicine=True)
    assert msg.status == "sent"


def test_the_screen_is_told_to_ask(signed_in, make_patient, day):
    desk, p = signed_in("desk"), make_patient()
    url = f"/api/conversations/{p.id}/send"
    r = desk.post(url, json={"text": "Botox on Friday?"})
    assert r.status_code == 428 and "botox" in r.json()["detail"]
    assert desk.post(url, json={"text": "Botox on Friday?", "confirm_medicine": True}).status_code == 200


def test_an_ai_reply_that_names_a_medicine_goes_to_a_person(monkeypatch, patient_ai):
    from app.modules.ai_agent import service

    monkeypatch.setattr(service, "ai_on", lambda **_: True)
    monkeypatch.setattr(service, "_generate", lambda *a, **k: service.ReplyDraft(sms="We can do Botox Friday", needs_human=False, reason=""))
    d = ai_agent.draft_reply({"patient_message": "Friday?", "clinic_name": "Glow"})
    assert d.needs_human and "medicine" in d.reason


def _approved(db, tenant, patient):
    a = actions.create_action(db, patient, "reply", source="reply", channel="sms")
    actions.apply_draft(db, a, action_text="SMS reply", body="See you Friday", subject=None, call_script=None,
                        sentiment="neutral", channel="sms", model="t", fallback=False)
    actions.approve(db, tenant.id, a.id, "desk@example.com")
    return a


def test_pause_holds_what_is_waiting_and_refuses_new_sends(db, tenant, make_patient, signed_in, day):
    patient = make_patient()
    a = _approved(db, tenant, patient)
    desk, owner = signed_in("desk"), signed_in("owner")

    assert desk.post("/api/sending/pause").json() == {"paused": True, "held": 1}
    db.refresh(a)
    assert a.status == "awaiting_approval" and a.approved_by is None and a.draft_body == "See you Friday"
    assert outreach.send_action(db, a.id, datetime.now(timezone.utc)) == "noop"
    with pytest.raises(actions.ActionError, match="paused"):
        actions.approve(db, tenant.id, a.id, "desk@example.com")
    with pytest.raises(outreach.StaffTextError, match="paused"):
        outreach.send_staff_text(db, tenant.id, patient.id, "Hello", "desk@example.com")

    assert desk.post("/api/sending/resume").status_code == 403  # front desk can stop, not start
    assert owner.post("/api/sending/resume").status_code == 200
    actions.approve(db, tenant.id, a.id, "desk@example.com")
    assert outreach.send_action(db, a.id, datetime.now(timezone.utc)) == "sent"


def test_a_send_already_queued_does_not_go_out_while_paused(db, tenant, make_patient):
    a = _approved(db, tenant, make_patient())
    tenancy.set_sending_paused(db, tenant, True)
    assert outreach.send_action(db, a.id) == "paused"
    assert a.status == "awaiting_approval"


def test_help_is_still_answered_while_paused(db, tenant, make_patient):
    p = make_patient(phone="+16025550177")
    tenancy.set_sending_paused(db, tenant, True)
    assert outreach.record_inbound_sms(db, tenant.sms_from_number, p.phone, "HELP", "SM-h") == "help"


def test_send_all_leaves_a_medicine_reply_for_a_person(db, tenant, make_patient):
    a = actions.create_action(db, make_patient(), "reply", source="reply", channel="sms")
    actions.apply_draft(db, a, action_text="SMS reply", body="Botox on Friday works", subject=None, call_script=None,
                        sentiment="neutral", channel="sms", model="t", fallback=False)
    a.edited = True  # a person's own words: a card held by a pause keeps this
    out = actions.bulk_send(db, tenant.id, "sms", "desk@example.com")
    assert out["sent"] == 0 and "botox" in out["skipped"][0]["reason"]
    assert a.status == "awaiting_approval"


def test_the_log_keeps_no_patient_name(db, tenant, make_patient, day):
    typed, held = make_patient(first_name="Zelda", last_name="Quartz"), make_patient(first_name="Noa", last_name="Brook")
    outreach.send_staff_text(db, tenant.id, typed.id, "Botox on Friday works", "desk@example.com", confirm_medicine=True)
    reply = actions.create_action(db, typed, "reply", source="reply", channel="sms")
    actions.apply_draft(db, reply, action_text="SMS reply", body="Botox on Friday works", subject=None, call_script=None,
                        sentiment="neutral", channel="sms", model="t", fallback=False)
    actions.approve(db, tenant.id, reply.id, "desk@example.com", confirm_medicine=True)
    _approved(db, tenant, held)
    actions.hold_approved(db, tenant.id)

    rows = db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant.id,
                                               AuditEvent.event_type.in_(["medicine_confirmed", "held"]))).all()
    assert sorted({r.event_type for r in rows}) == ["held", "medicine_confirmed"] and len(rows) >= 3
    assert not [r.summary for r in rows for word in ("Zelda", "Quartz", "Noa", "Brook") if word in r.summary]
