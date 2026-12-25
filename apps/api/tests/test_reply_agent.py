"""The reply agent: STOP/HELP/START by code, AI drafts, the auto-reply switch and its guards. The AI and the SMS provider are faked."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.modules import actions, ai_agent, outreach
from app.modules.ai_agent import ReplyAnalysis, ReplyDraft
from app.modules.ai_agent import service as ai_service
from app.modules.outreach import service as out_service

pytestmark = pytest.mark.usefixtures("patient_ai")  # what happens when it is off: test_no_patient_data_to_ai.py

NOON = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)  # 10:00 in Phoenix


@pytest.fixture
def sms(monkeypatch):
    """A spy that records every text. Nothing real is sent."""
    sent = []
    monkeypatch.setattr(out_service, "get_sms_provider",
                        lambda: SimpleNamespace(name="spy", send=lambda to, body, frm: sent.append(body) or f"id-{len(sent)}"))
    return sent


@pytest.fixture
def queued(monkeypatch):
    """Capture the tasks the webhook enqueues instead of calling the worker."""
    tasks = []
    monkeypatch.setattr(out_service, "enqueue", lambda queue, path, payload, task_id=None, run_at=None: tasks.append((path, payload)))
    return tasks


def ai(monkeypatch, intent="booking_request", sms_text="Hi Ana, we would love to see you. What day suits you?", needs_human=False):
    monkeypatch.setattr(ai_agent, "classify_reply", lambda text: ReplyAnalysis(sentiment="neutral", intent=intent, summary="Patient wants to book"))
    monkeypatch.setattr(ai_agent, "draft_reply", lambda facts: ReplyDraft(sms=sms_text, needs_human=needs_human, reason="test"))


def inbound(db, tenant, patient, text, sid):
    """The webhook step, then the worker step."""
    result = outreach.record_inbound_sms(db, tenant.sms_from_number, patient.phone, text, sid)
    msg = db.scalar(select(out_service.Message).where(out_service.Message.provider_message_id == sid))
    return result, msg


def process(db, msg):
    return outreach.process_inbound(db, msg.id)


# ---------- commands: code only ----------

def test_help_is_answered_by_code_and_start_opts_back_in(db, tenant, make_patient, sms, queued):
    p = make_patient()
    assert inbound(db, tenant, p, "HELP", "SM-1")[0] == "help"
    assert len(sms) == 1 and "STOP" in sms[0] and tenant.name in sms[0]
    assert queued == []  # the AI was never asked

    outreach.record_inbound_sms(db, tenant.sms_from_number, p.phone, "STOP", "SM-2")
    db.refresh(p)
    assert p.sms_opt_in is False
    assert outreach.record_inbound_sms(db, tenant.sms_from_number, p.phone, "START", "SM-3") == "opted_in"
    db.refresh(p)
    assert p.sms_opt_in is True and p.sms_opted_out_at is None
    assert queued == []


def test_a_normal_message_is_queued_for_the_agent(db, tenant, make_patient, queued):
    p = make_patient()
    result, msg = inbound(db, tenant, p, "Can I come on Friday?", "SM-1")
    assert result == "queued" and msg.status == "received"
    assert queued == [("/internal/inbound/process", {"message_id": str(msg.id)})]


# ---------- the agent, auto-reply off (the default) ----------

def test_with_auto_reply_off_the_agent_writes_a_draft_for_staff(db, tenant, make_patient, monkeypatch, queued):
    ai(monkeypatch)
    p = make_patient()
    _, msg = inbound(db, tenant, p, "Can I come on Friday?", "SM-1")
    assert out_service.auto_reply_enabled(tenant) is False
    assert process(db, msg) == "draft_ready"
    a = db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id, actions.Action.kind == "reply"))
    assert a.status == "awaiting_approval" and a.draft_body.startswith("Hi Ana") and a.channel == "sms"
    assert db.scalar(select(actions.Outbox).where(actions.Outbox.action_id == a.id)) is None  # nothing queued to send
    assert process(db, msg) == "noop"  # a second run does nothing


# ---------- auto-reply on ----------

def test_with_auto_reply_on_the_reply_is_sent_without_approval(db, tenant, make_patient, monkeypatch, sms, queued):
    ai(monkeypatch)
    tenant.settings = {"sms_auto_reply": True}
    p = make_patient()
    _, msg = inbound(db, tenant, p, "Can I come on Friday?", "SM-1")
    assert process(db, msg) == "auto_replied"
    a = db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id, actions.Action.kind == "reply"))
    assert a.status == "approved" and a.approved_by == out_service.AUTO_REPLY_BY
    assert db.scalar(select(actions.Outbox).where(actions.Outbox.action_id == a.id)) is not None
    assert outreach.send_action(db, a.id, NOON) == "sent"  # same send path: consent, quiet hours, audit
    assert sms and sms[-1].startswith("Hi Ana") and sms[-1].endswith("Reply STOP to opt out.")


def test_auto_reply_still_respects_consent_and_quiet_hours(db, tenant, make_patient, monkeypatch, sms, queued):
    ai(monkeypatch)
    tenant.settings = {"sms_auto_reply": True}
    p = make_patient()
    _, msg = inbound(db, tenant, p, "Can I come on Friday?", "SM-1")
    process(db, msg)
    a = db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id, actions.Action.kind == "reply"))
    night = datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc)  # 01:00 in Phoenix
    assert outreach.send_action(db, a.id, night) == "rescheduled" and sms == []


def test_auto_reply_has_a_daily_cap_per_patient(db, tenant, make_patient, monkeypatch, queued):
    ai(monkeypatch)
    tenant.settings = {"sms_auto_reply": True}
    p = make_patient()
    for _ in range(out_service.AUTO_REPLIES_PER_DAY):
        a = actions.create_action(db, p, "reply", source="reply", channel="sms")
        a.approved_by, a.status = out_service.AUTO_REPLY_BY, "done"  # old, finished replies
    _, msg = inbound(db, tenant, p, "Can I come on Friday?", "SM-1")
    assert process(db, msg) == "draft_ready"  # the cap was reached: staff decide


# ---------- the agent hands over to a person ----------

def test_a_draft_that_needs_a_human_never_auto_sends(db, tenant, make_patient, monkeypatch, queued):
    ai(monkeypatch, needs_human=True, sms_text="Please call us to talk about it.")
    tenant.settings = {"sms_auto_reply": True}  # even with auto-reply on
    p = make_patient()
    _, msg = inbound(db, tenant, p, "Is this safe?", "SM-1")
    assert process(db, msg) == "escalated"
    a = db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id))
    assert a.kind == "reply_followup" and a.channel == "call" and "Please call us" in a.draft_body
    assert db.scalar(select(actions.Outbox)) is None


def test_a_complaint_goes_to_staff(db, tenant, make_patient, monkeypatch, queued):
    ai(monkeypatch, intent="complaint")
    tenant.settings = {"sms_auto_reply": True}
    p = make_patient()
    _, msg = inbound(db, tenant, p, "That was a bad experience", "SM-1")
    assert process(db, msg) == "escalated"
    a = db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id))
    assert a.variant == "recovery"


def test_thanks_gets_no_answer(db, tenant, make_patient, monkeypatch, queued):
    ai(monkeypatch, intent="other")
    tenant.settings = {"sms_auto_reply": True}
    p = make_patient()
    _, msg = inbound(db, tenant, p, "Thanks!", "SM-1")
    assert process(db, msg) == "recorded"
    assert db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id)) is None


# ---------- the draft itself ----------

def test_sensitive_words_force_a_human_even_if_the_ai_says_it_is_fine(monkeypatch):
    monkeypatch.setattr(ai_service, "_generate", lambda *a, **k: ReplyDraft(sms="Sure, come in.", needs_human=False, reason="ok"))
    s = ai_service.get_settings()
    monkeypatch.setattr(s, "ai_enabled", True)
    monkeypatch.setattr(s, "gcp_project", "p")
    assert ai_service.draft_reply({"patient_message": "Can I book? I am pregnant"}).needs_human is True
    assert ai_service.draft_reply({"patient_message": "Can I book for Friday?"}).needs_human is False


def test_a_draft_that_states_a_price_needs_a_human(monkeypatch):
    monkeypatch.setattr(ai_service, "_generate", lambda *a, **k: ReplyDraft(sms="It costs $200.", needs_human=False, reason="ok"))
    s = ai_service.get_settings()
    monkeypatch.setattr(s, "ai_enabled", True)
    monkeypatch.setattr(s, "gcp_project", "p")
    assert ai_service.draft_reply({"patient_message": "Friday?"}).needs_human is True


def test_if_the_ai_fails_a_person_takes_over(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(ai_service, "_generate", boom)
    s = ai_service.get_settings()
    monkeypatch.setattr(s, "ai_enabled", True)
    monkeypatch.setattr(s, "gcp_project", "p")
    d = ai_service.draft_reply({"patient_message": "Friday?"})
    assert d.needs_human is True and d.sms == ""
