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


def test_auto_reply_is_labelled_as_the_ai(db, tenant, make_patient, monkeypatch, sms, client):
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
