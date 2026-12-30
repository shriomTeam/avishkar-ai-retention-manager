"""Puts the patient's events in order and fills in what they point to. Events hold ids only; names, message text and
visit details are read from their own tables here."""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules import audit
from app.modules.actions import Action
from app.modules.outreach import Message
from app.modules.patients import Appointment, Patient

# Staff and send events already in the audit log, then the timeline's own. Replies come from "reply", so the audit
# log's "reply_received" is not listed: it would show each one twice.
TYPES = ["message_sent", "delivered", "delivery_failed", "send_failed", "not_confirmed", "blocked", "help_text_sent", "reply",
         "call_done", "call_attempt", "skip", "opt_out", "opt_in", "do_not_contact", "record_added", "record_changed",
         "booked", "booking_changed", "booking_cancelled", "no_show", "visit", "booking_channel_set",
         "sentiment_corrected", "anonymised"]


def timeline(db: Session, patient: Patient) -> dict:
    events = audit.for_patient(db, patient.tenant_id, patient.id, TYPES)
    acts = {a.id: a for a in db.scalars(select(Action).where(
        Action.tenant_id == patient.tenant_id, Action.patient_id == patient.id))}
    messages = list(db.scalars(select(Message).where(
        Message.tenant_id == patient.tenant_id, Message.patient_id == patient.id)))
    by_id = {str(m.id): m for m in messages}
    by_action = {m.action_id: m for m in messages if m.direction == "out" and m.action_id}
    appointments = list(db.scalars(select(Appointment).where(
        Appointment.tenant_id == patient.tenant_id, Appointment.patient_id == patient.id)
        .order_by(Appointment.start_at.desc())))
    by_appointment = {str(a.id): a for a in appointments}

    out = [_entry(e, acts.get(e.action_id), by_id, by_action, by_appointment) for e in events]
    out.sort(key=lambda x: x.pop("_order"), reverse=True)
    return {
        "patient": {"id": str(patient.id), "name": patient.full_name, "anonymised": patient.anonymised_at is not None, "phone": patient.phone, "email": patient.email,
                    "sms_opted_out": patient.sms_opted_out_at is not None,
                    "email_opted_out": patient.email_opted_out_at is not None},
        "appointments": [{"id": str(a.id), "service": a.service_name, "start_at": a.start_at.isoformat(),
                          "status": a.status, "booking_channel": a.booking_channel} for a in appointments],
        "events": out,
    }


def _entry(e, action: Action | None, by_id: dict, by_action: dict, by_appointment: dict) -> dict:
    meta = e.meta or {}
    message = by_id.get(meta.get("message_id", ""))
    if message is None and e.event_type in ("message_sent", "delivery_failed", "send_failed", "not_confirmed"):
        message = by_action.get(e.action_id)
    appt = by_appointment.get(meta.get("appointment_id", ""))

    at: datetime | None = e.ts
    if meta.get("at"):
        at = datetime.fromisoformat(meta["at"])
    if e.event_type == "booked" and appt is not None:
        at = appt.booked_at  # never the visit date: a booking with no date has none
    elif meta.get("date_unknown"):
        at = None

    return {
        "_order": (at or e.ts, e.id),
        "id": e.id,
        "type": "sent" if e.event_type == "message_sent" else e.event_type,
        "at": at.isoformat() if at else None,
        "actor": e.actor_id if e.actor_type == "user" else None,
        "outreach": action.kind if action else None,
        "channel": meta.get("channel") or (message.channel if message else action.channel if action else None),
        "message_id": str(message.id) if message else None,
        "text": message.body if message and e.event_type in ("message_sent", "not_confirmed", "reply", "help_text_sent") else None,
        "sentiment": message.sentiment if message and e.event_type == "reply" else None,
        "outcome": meta.get("outcome") or (action.call_outcome if action and e.event_type == "call_done" else None),
        "reason": meta.get("reason") or (action.skip_reason if action and e.event_type == "skip" else None),
        "service": appt.service_name if appt else None,
        "visit_at": appt.start_at.isoformat() if appt else None,
        "fields": meta.get("fields") or [],
        "consent_on": meta.get("consent_on") or [],
        "consent_off": meta.get("consent_off") or [],
        "via": meta.get("via"),
        "to": meta.get("to"),
        "demo": e.event_type == "message_sent" and e.summary.endswith("(demo mode)"),  # the patient never got it
    }


def patient_of(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> Patient | None:
    p = db.get(Patient, patient_id)
    return p if p is not None and p.tenant_id == tenant_id else None
