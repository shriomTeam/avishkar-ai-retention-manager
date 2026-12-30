"""Conversations: the messages between the clinic (and its AI agent) and each patient.

Read only, plus the draft the agent wrote for a patient's reply. Staff approve or skip a draft with the normal
action endpoints (/actions/{id}/approve and /actions/{id}/skip).
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.message_rules import MedicineNamed
from app.core.security import Principal, require
from app.modules import ai_agent, patients
from app.modules.actions import Action
from app.modules.outreach.models import Message
from app.modules.outreach.service import (
    AUTO_REPLY_BY,
    PHONE_APP,
    SMS_FOOTERS,
    StaffTextError,
    auto_reply_enabled,
    reply_channel,
    resolve_conversation,
    send_staff_text,
    waiting_inbound,
)
from app.modules.tenancy import get_tenant

router = APIRouter(prefix="/conversations", tags=["conversations"])

REPLY_KINDS = ("reply", "reply_followup")  # a draft the agent wrote / a reply that needs a person


def _text(m: Message) -> str:
    body = m.body
    for footer in SMS_FOOTERS.values():
        body = body.removesuffix(footer)
    return body  # the footer is legal text, not part of the conversation


def _pending(db: Session, tenant_id: uuid.UUID, patient_ids: list[uuid.UUID] | None = None) -> list[Action]:
    q = select(Action).where(Action.tenant_id == tenant_id, Action.kind.in_(REPLY_KINDS),
                             Action.status == "awaiting_approval").order_by(Action.created_at)
    if patient_ids is not None:
        q = q.where(Action.patient_id.in_(patient_ids))
    return list(db.scalars(q))


def _state(last: Message, pending: Action | None, auto_by: bool) -> tuple[str, str]:
    """A short code and a label for the list: what happens next with this patient."""
    if pending is not None:
        if pending.kind == "reply":
            return "draft", "Draft to approve"
        return "human", "Needs a person"
    if last.direction == "in":
        return "patient", "Patient wrote"
    if last.status == "unconfirmed":
        return "sent", "Not confirmed"
    return ("auto", "AI replied") if auto_by else ("sent", "Sent")


def _sender(m: Message, action: Action | None) -> str:
    if m.direction == "in":
        return "Patient"
    if m.provider == PHONE_APP:
        return "Sent from the clinic's phone"
    if action is None:
        return "Automatic reply"  # for example the HELP answer
    who = action.approved_by or ""
    if action.kind == "staff_message":
        return f"Staff: {who}"
    if action.kind == "reply":
        return "AI reply (auto-reply)" if who == AUTO_REPLY_BY else f"AI reply, approved by {who}"
    return f"Message, approved by {who}" if who else "Message"


@router.get("")
def list_conversations(filter: str = Query("all", pattern="^(all|needs_reply)$"), limit: int = Query(100, ge=1, le=200),
                       p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    last_per_patient = (select(Message).where(Message.tenant_id == p.tenant_id)
                        .distinct(Message.patient_id).order_by(Message.patient_id, Message.created_at.desc()).subquery())
    latest = db.scalars(select(Message).join(last_per_patient, Message.id == last_per_patient.c.id)
                        .order_by(Message.created_at.desc()).limit(limit)).all()
    ids = [m.patient_id for m in latest]
    people = patients.get_patients(db, p.tenant_id, ids)
    pending = {}
    for a in _pending(db, p.tenant_id, ids):
        pending.setdefault(a.patient_id, a)
    actions_by_id = {a.id: a for a in db.scalars(select(Action).where(Action.id.in_([m.action_id for m in latest if m.action_id])))}
    out = []
    for m in latest:
        pat, pend = people.get(m.patient_id), pending.get(m.patient_id)
        if pat and pat.anonymised_at:
            continue
        act = actions_by_id.get(m.action_id) if m.action_id else None
        state, label = _state(m, pend, bool(act and act.kind == "reply" and act.approved_by == AUTO_REPLY_BY))
        # A patient's text with no open card is dealt with (STOP, "thanks", resolved by staff), once it has been processed.
        if filter == "needs_reply" and state not in ("draft", "human") and not (state == "patient" and m.status == "received"):
            continue
        out.append({"patient_id": str(m.patient_id), "name": pat.full_name if pat else "Patient", "channel": m.channel,
                    "direction": m.direction, "preview": _text(m)[:140], "at": m.created_at.isoformat(),
                    "state": state, "state_label": label})
    return out


@router.get("/{patient_id}")
def get_conversation(patient_id: uuid.UUID, p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    pat = patients.get_patients(db, p.tenant_id, [patient_id]).get(patient_id)
    if pat is None:
        raise HTTPException(404, "Patient not found")
    msgs = list(reversed(db.scalars(select(Message).where(Message.tenant_id == p.tenant_id, Message.patient_id == patient_id)
                                    .order_by(Message.created_at.desc()).limit(200)).all()))
    acts = {a.id: a for a in db.scalars(select(Action).where(Action.id.in_([m.action_id for m in msgs if m.action_id])))}
    tenant = get_tenant(db, p.tenant_id)
    return {
        "patient": {"id": str(pat.id), "name": pat.full_name, "phone": pat.phone, "email": pat.email, "sms_opt_in": pat.sms_opt_in,
                    "sms_opted_out": pat.sms_opted_out_at is not None, "whatsapp_opted_out": pat.whatsapp_opted_out_at is not None},
        "reply_channel": reply_channel(db, tenant, patient_id),  # what a typed answer goes out as
        "auto_reply": auto_reply_enabled(tenant), "auto_reply_available": ai_agent.patient_data_allowed(),
        "waiting": len(waiting_inbound(db, p.tenant_id, patient_id)),  # patient texts nobody has answered yet
        "messages": [{"id": str(m.id), "direction": m.direction, "channel": m.channel, "subject": m.subject, "text": _text(m),
                      "at": m.created_at.isoformat(), "status": m.status, "error": m.error,
                      "sender": _sender(m, acts.get(m.action_id) if m.action_id else None)} for m in msgs],
        "pending": [{"id": str(a.id), "kind": a.kind, "channel": a.channel, "context": a.context,
                     "draft": a.draft_body or "", "can_send": a.kind == "reply"} for a in _pending(db, p.tenant_id, [patient_id])],
    }


@router.post("/{patient_id}/resolve")
def resolve(patient_id: uuid.UUID, p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    """Staff handled a 'needs a person' message. The agent can answer this patient again."""
    if patients.get_patients(db, p.tenant_id, [patient_id]).get(patient_id) is None:
        raise HTTPException(404, "Patient not found")
    try:
        return resolve_conversation(db, p.tenant_id, patient_id, p.email)
    except LookupError:
        raise HTTPException(409, "Nothing to resolve: this message was already handled") from None


class SendBody(BaseModel):
    text: str
    channel: Literal["sms", "whatsapp"] | None = None  # what the page showed; None = decide now
    confirm_medicine: bool = False


@router.post("/{patient_id}/send")
def send(patient_id: uuid.UUID, body: SendBody, p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    """A clinic person types a text to the patient. Goes out now, under the same consent and quiet-hours rules."""
    if patients.get_patients(db, p.tenant_id, [patient_id]).get(patient_id) is None:
        raise HTTPException(404, "Patient not found")
    try:
        msg = send_staff_text(db, p.tenant_id, patient_id, body.text, p.email, body.channel, body.confirm_medicine)
    except StaffTextError as exc:
        raise HTTPException(409, str(exc)) from None
    except MedicineNamed as exc:
        raise HTTPException(428, str(exc)) from None
    return {"id": str(msg.id), "status": msg.status}
