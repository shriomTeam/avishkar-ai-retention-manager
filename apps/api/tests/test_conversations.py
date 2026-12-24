"""Conversations: the thread with each patient, the agent's draft waiting for approval, and who sent each reply."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.main import create_app
from app.modules import actions, ai_agent, outreach
from app.modules.ai_agent import ReplyAnalysis, ReplyDraft
from app.modules.audit import AuditEvent
from app.modules.outreach import service as out_service

NOON = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)  # 10:00 in Phoenix


@pytest.fixture
def sms(monkeypatch):
    sent = []
    monkeypatch.setattr(out_service, "get_sms_provider",
                        lambda: SimpleNamespace(name="spy", send=lambda to, body, frm: sent.append(body) or f"id-{len(sent)}"))
    monkeypatch.setattr(out_service, "enqueue", lambda *a, **k: None)
    return sent


@pytest.fixture
def client(db, tenant):
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: Principal(owner.id, tenant.id, "owner", owner.email)
    return TestClient(app)


def _agent(monkeypatch, text="Hi Ana, what day suits you?"):
    monkeypatch.setattr(ai_agent, "classify_reply", lambda t: ReplyAnalysis(sentiment="neutral", intent="booking_request", summary="x"))
    monkeypatch.setattr(ai_agent, "draft_reply", lambda facts: ReplyDraft(sms=text, needs_human=False, reason="t"))


def _patient_writes(db, tenant, patient, text="Can I come on Friday?"):
    outreach.record_inbound_sms(db, tenant.sms_from_number, patient.phone, text, "SM-1")
    msg = db.scalar(select(out_service.Message).where(out_service.Message.provider_message_id == "SM-1"))
    outreach.process_inbound(db, msg.id)


def test_with_auto_reply_off_the_draft_waits_in_the_conversation_and_staff_send_it(db, tenant, make_patient, monkeypatch, sms, client):
    _agent(monkeypatch)
    p = make_patient(first_name="Ana", last_name="Diaz")
    _patient_writes(db, tenant, p)

    row = client.get("/api/conversations").json()[0]
    assert row["name"] == "Ana Diaz" and row["state"] == "draft" and row["direction"] == "in"

    thread = client.get(f"/api/conversations/{p.id}").json()
    assert [m["direction"] for m in thread["messages"]] == ["in"] and thread["auto_reply"] is False
    pending = thread["pending"][0]
    assert pending["draft"].startswith("Hi Ana") and pending["can_send"] is True and sms == []  # nothing sent yet

    actions.approve(db, tenant.id, pending["id"], "owner@example.com")  # what the Send button does
    a = actions.get_action(db, pending["id"])
    assert outreach.send_action(db, a.id, NOON) == "sent"

    thread = client.get(f"/api/conversations/{p.id}").json()
    assert thread["pending"] == []
    out = thread["messages"][-1]
    assert out["direction"] == "out" and out["sender"] == "AI reply, approved by owner@example.com"
    assert "Reply STOP" not in out["text"]  # the legal footer is not shown as chat
    assert client.get("/api/conversations").json()[0]["state"] == "sent"


def test_auto_reply_is_labelled_as_the_ai(db, tenant, make_patient, monkeypatch, sms, client, patient_ai):
    _agent(monkeypatch)
    tenant.settings = {"sms_auto_reply": True}
    p = make_patient()
    _patient_writes(db, tenant, p)
    a = db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id, actions.Action.kind == "reply"))
    outreach.send_action(db, a.id, NOON)
    thread = client.get(f"/api/conversations/{p.id}").json()
    assert thread["auto_reply"] is True and thread["messages"][-1]["sender"] == "AI reply (auto-reply)"
    assert client.get("/api/conversations").json()[0]["state"] == "auto"


def test_a_reply_that_needs_a_person_cannot_be_sent_from_the_draft(db, tenant, make_patient, monkeypatch, sms, client):
    monkeypatch.setattr(ai_agent, "classify_reply", lambda t: ReplyAnalysis(sentiment="negative", intent="complaint", summary="Unhappy"))
    monkeypatch.setattr(ai_agent, "draft_reply", lambda f: ReplyDraft(sms="Sorry to hear that.", needs_human=True, reason="t"))
    p = make_patient()
    _patient_writes(db, tenant, p, "I am not happy")
    row = client.get("/api/conversations").json()[0]
    assert row["state"] == "human"
    assert client.get(f"/api/conversations/{p.id}").json()["pending"][0]["can_send"] is False


def test_needs_reply_filter_and_other_clinics_are_hidden(db, tenant, make_patient, monkeypatch, sms, client):
    _agent(monkeypatch)
    p, q = make_patient(), make_patient()
    _patient_writes(db, tenant, p)
    db.add(out_service.Message(tenant_id=tenant.id, patient_id=q.id, channel="sms", direction="out", body="Hello",
                               provider="spy", status="sent"))
    db.flush()
    assert len(client.get("/api/conversations").json()) == 2
    only = client.get("/api/conversations?filter=needs_reply").json()
    assert [r["patient_id"] for r in only] == [str(p.id)]
    assert client.get("/api/conversations/00000000-0000-0000-0000-000000000000").status_code == 404


# ---------- resolve: staff handled a "needs a person" card, the agent can go on ----------

def _needs_person(monkeypatch):
    monkeypatch.setattr(ai_agent, "classify_reply", lambda t: ReplyAnalysis(sentiment="neutral", intent="question", summary="Asks about services"))
    monkeypatch.setattr(ai_agent, "draft_reply", lambda f: ReplyDraft(sms="", needs_human=True, reason="no facts"))


def _text(db, tenant, patient, body, sid):
    outreach.record_inbound_sms(db, tenant.sms_from_number, patient.phone, body, sid)
    m = db.scalar(select(out_service.Message).where(out_service.Message.provider_message_id == sid))
    outreach.process_inbound(db, m.id)
    return m


def test_open_person_card_blocks_new_drafts_until_staff_resolve_it(db, tenant, make_patient, monkeypatch, sms, client, patient_ai):
    tasks = []
    monkeypatch.setattr(out_service, "enqueue", lambda queue, path, payload, task_id=None, run_at=None: tasks.append((path, payload)))
    p = make_patient()
    _needs_person(monkeypatch)
    _text(db, tenant, p, "what services do you provide", "SM-1")
    newest = _text(db, tenant, p, "do you have openings next Tuesday?", "SM-2")  # no new card: one is already open
    thread = client.get(f"/api/conversations/{p.id}").json()
    assert [x["kind"] for x in thread["pending"]] == ["reply_followup"] and thread["waiting"] == 2
    assert len(db.scalars(select(actions.Action).where(actions.Action.patient_id == p.id)).all()) == 1  # still one card

    # The agent can now answer, so the reply is a normal draft.
    _agent(monkeypatch, "Hi, we do have Tuesday openings. What time suits you?")
    tasks.clear()  # the two inbound texts queued their own tasks
    r = client.post(f"/api/conversations/{p.id}/resolve")
    assert r.status_code == 200 and r.json() == {"resolved": 1, "waiting": 2, "reprocessing": True}
    assert tasks == [("/internal/inbound/process", {"message_id": str(newest.id), "again": True})]  # only the newest text
    a = db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id, actions.Action.kind == "reply_followup"))
    assert a.status == "done" and a.call_outcome == "resolved"

    assert outreach.process_inbound(db, newest.id, again=True) == "draft_ready"  # what the worker does with the task
    draft = client.get(f"/api/conversations/{p.id}").json()["pending"]
    assert [d["kind"] for d in draft] == ["reply"] and draft[0]["draft"].startswith("Hi, we do have Tuesday")
    logged = db.scalars(select(AuditEvent.event_type).where(AuditEvent.patient_id == p.id)).all()
    assert logged.count("reply_received") == 2  # SM-1 and SM-2 once each: the second run did not log again


def test_resolve_twice_and_when_nothing_is_open(db, tenant, make_patient, monkeypatch, sms, client):
    monkeypatch.setattr(out_service, "enqueue", lambda *a, **k: None)
    p = make_patient()
    assert client.post(f"/api/conversations/{p.id}/resolve").status_code == 409  # nothing open
    _needs_person(monkeypatch)
    _text(db, tenant, p, "what services do you provide", "SM-1")
    assert client.post(f"/api/conversations/{p.id}/resolve").status_code == 200
    assert client.post(f"/api/conversations/{p.id}/resolve").status_code == 409  # double click
    assert client.post("/api/conversations/00000000-0000-0000-0000-000000000000/resolve").status_code == 404


def test_resolve_with_no_unanswered_text_only_closes_the_card(db, tenant, make_patient, monkeypatch, sms, client):
    tasks = []
    monkeypatch.setattr(out_service, "enqueue", lambda *a, **k: tasks.append(a))
    p = make_patient()
    _needs_person(monkeypatch)
    _text(db, tenant, p, "what services do you provide", "SM-1")
    db.add(out_service.Message(tenant_id=tenant.id, patient_id=p.id, channel="sms", direction="out", body="Called her",
                               provider="spy", status="sent"))  # staff already answered
    db.flush()
    tasks.clear()  # the inbound text queued its own task
    r = client.post(f"/api/conversations/{p.id}/resolve").json()
    assert r == {"resolved": 1, "waiting": 0, "reprocessing": False} and tasks == []


# ---------- staff type their own text ----------

def test_staff_text_goes_out_and_replaces_the_ai_draft(db, tenant, make_patient, monkeypatch, sms, client):
    _agent(monkeypatch)
    monkeypatch.setattr(out_service, "_quiet_until", lambda t, n: None)
    p = make_patient(first_name="Ana", last_name="Diaz")
    _patient_writes(db, tenant, p)
    r = client.post(f"/api/conversations/{p.id}/send", json={"text": "Hi Ana, Friday at 3 works."})
    assert r.status_code == 200 and sms[-1].startswith("Hi Ana, Friday") and sms[-1].endswith("Reply STOP to opt out.")
    thread = client.get(f"/api/conversations/{p.id}").json()
    assert thread["pending"] == []  # the AI draft is skipped: a person answered
    assert thread["messages"][-1]["sender"].startswith("Staff: ")
    # a second text works: the one-open-action rule does not block staff
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "See you then."}).status_code == 200


def test_staff_text_closes_a_needs_a_person_card(db, tenant, make_patient, monkeypatch, sms, client):
    monkeypatch.setattr(ai_agent, "classify_reply", lambda t: ReplyAnalysis(sentiment="negative", intent="complaint", summary="unhappy"))
    monkeypatch.setattr(ai_agent, "draft_reply", lambda facts: ReplyDraft(sms="", needs_human=True, reason="t"))
    monkeypatch.setattr(out_service, "_quiet_until", lambda t, n: None)
    tenant.settings = {"sms_auto_reply": True}
    p = make_patient()
    _patient_writes(db, tenant, p, "That was bad")
    assert client.get(f"/api/conversations/{p.id}").json()["pending"][0]["can_send"] is False
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "I am sorry. Can I call you?"}).status_code == 200
    assert client.get(f"/api/conversations/{p.id}").json()["pending"] == []


def test_staff_text_respects_consent_quiet_hours_and_length(db, tenant, make_patient, monkeypatch, sms, client):
    p = make_patient()
    monkeypatch.setattr(out_service, "_quiet_until", lambda t, n: datetime(2026, 12, 1, 16, tzinfo=timezone.utc))
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "Hello"}).status_code == 409  # quiet hours
    monkeypatch.setattr(out_service, "_quiet_until", lambda t, n: None)
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "   "}).status_code == 409
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "x" * 1001}).status_code == 409
    p.sms_opt_in = False
    db.flush()
    assert client.post(f"/api/conversations/{p.id}/send", json={"text": "Hello"}).status_code == 409  # no consent
    assert sms == []


def test_without_the_ai_resolve_closes_the_card_for_good(db, tenant, make_patient, monkeypatch, sms, client):
    """Nobody but staff reads patient texts, so nothing is handed back to the agent, which would open the same card again."""
    tasks = []
    monkeypatch.setattr(out_service, "enqueue", lambda queue, path, payload, task_id=None, run_at=None: tasks.append(payload))
    p = make_patient()
    m = _text(db, tenant, p, "Hi, how much is a filler session?", "SM-1")
    thread = client.get(f"/api/conversations/{p.id}").json()
    assert thread["auto_reply_available"] is False
    assert [x["context"] for x in thread["pending"]] == ['Patient wrote: "Hi, how much is a filler session?"']
    waiting = lambda: [r["patient_id"] for r in client.get("/api/conversations?filter=needs_reply").json()]  # noqa: E731
    assert waiting() == [str(p.id)]

    tasks.clear()
    r = client.post(f"/api/conversations/{p.id}/resolve").json()
    assert r["resolved"] == 1 and r["reprocessing"] is False and tasks == [] and m.status == "processed"
    assert client.get(f"/api/conversations/{p.id}").json()["pending"] == [] and waiting() == []


def test_stop_needs_no_reply(db, tenant, make_patient, sms, client):
    p = make_patient()
    assert outreach.record_inbound_sms(db, tenant.sms_from_number, p.phone, "STOP", "SM-stop") == "opted_out"
    assert client.get("/api/conversations?filter=needs_reply").json() == []
    assert [r["patient_id"] for r in client.get("/api/conversations").json()] == [str(p.id)]
