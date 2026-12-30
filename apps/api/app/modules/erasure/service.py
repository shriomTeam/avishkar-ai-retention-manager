"""One patient's own requests: a copy of their data, or anonymising them.

Anonymising removes who the person is and what was written to or by them. It keeps what happened: dates,
services, amounts, statuses and channels, under the same random id, so reports give the same numbers.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.modules import audit, patients
from app.modules.actions import Action, MessageFeedback, Outbox
from app.modules.connectors import Connection
from app.modules.nurture import NurtureJourney
from app.modules.outreach import Message
from app.modules.sync import IngestEvent
from app.modules.translation import Translation

_NOT_SENT = ("pending_ai", "awaiting_approval", "approved")


def _rows(db: Session, model, patient: patients.Patient, *names: str) -> list[dict]:
    found = db.scalars(select(model).where(model.tenant_id == patient.tenant_id, model.patient_id == patient.id)
                       .order_by(model.id))
    return [{n: getattr(row, n) for n in names} for row in found]


def export(db: Session, patient: patients.Patient) -> dict:
    """A copy of what is held about one patient (GDPR access request). Staff are not named in it."""
    return {
        "profile": {n: getattr(patient, n) for n in (
            "first_name", "last_name", "email", "phone", "gender", "source", "external_id", "sms_opt_in",
            "email_opt_in", "whatsapp_opt_in", "sms_opted_out_at", "email_opted_out_at", "whatsapp_opted_out_at", "visit_count", "last_visit_at", "next_appt_at",
            "ltv", "main_treatment", "primary_provider", "segment", "risk_level", "signals", "created_at")},
        "appointments": _rows(db, patients.Appointment, patient, "service_name", "provider_name", "start_at",
                              "booked_at", "status", "price", "booking_channel"),
        "purchases": _rows(db, patients.Sale, patient, "number", "sold_at", "total", "status", "lines"),
        "packages": _rows(db, patients.PatientPackage, patient, "kind", "name", "sessions_remaining", "expires_at",
                          "active"),
        "do_not_contact": _rows(db, patients.Suppression, patient, "reason", "created_at", "lifted_at"),
        "messages": _rows(db, Message, patient, "created_at", "channel", "direction", "subject", "body", "status",
                          "sentiment"),
        "cards": [{**row, "call_note": (row.pop("meta") or {}).get("call_note")} for row in _rows(
            db, Action, patient, "created_at", "kind", "channel", "status", "context", "reason", "draft_subject",
            "draft_body", "call_script", "sentiment", "meta")],
        "follow_up_cycles": _rows(db, NurtureJourney, patient, "service_name", "last_visit_at", "due_on", "stage"),
        "activity_log": [{"at": e.ts, "what": e.summary} for e in audit.all_for_patient(db, patient.tenant_id, patient.id)],
    }


def _conflict(a: patients.Patient, b: patients.Patient) -> bool:
    """Two different emails, or two different phones: not to be taken for one person."""
    return bool((a.email and b.email and a.email.lower() != b.email.lower()) or (a.phone and b.phone and a.phone != b.phone))


def _sharing(db: Session, p: patients.Patient) -> list[patients.Patient]:
    by = []
    if p.email:
        by.append(func.lower(patients.Patient.email) == p.email.lower())
    if p.phone:
        by.append(patients.Patient.phone == p.phone)
    if not by:
        return []
    return list(db.scalars(select(patients.Patient).where(
        patients.Patient.tenant_id == p.tenant_id, patients.Patient.id != p.id,
        patients.Patient.anonymised_at.is_(None), or_(*by)).order_by(patients.Patient.id)))


def preview(db: Session, patient: patients.Patient) -> list[tuple[patients.Patient, bool]]:
    """The other records that share an email or phone, each with whether it looks like the same person: same name,
    and no email or phone that differs. That is only a suggestion: the owner chooses which to anonymise too."""
    group, others = {patient.id: patient}, {}
    todo = [patient]
    while todo:
        for other in _sharing(db, todo.pop()):
            if other.id in group:
                continue
            name = patients.name_key(other.first_name, other.last_name)
            if name and name == patients.name_key(patient.first_name, patient.last_name) and not any(
                    _conflict(other, member) for member in group.values()):
                group[other.id] = other
                others.pop(other.id, None)
                todo.append(other)
            else:
                others[other.id] = other
    del group[patient.id]
    return [(r, True) for r in group.values()] + [(r, False) for r in others.values()]


def anonymise(db: Session, patient: patients.Patient, user_email: str,
              include: set[uuid.UUID] = frozenset()) -> list[uuid.UUID]:
    """Anonymise the patient, and of the other records only those in `include` (see preview). Cannot be undone.
    Returns their ids. ValueError for an id that is not a related record: then nothing is changed."""
    related = {r.id: r for r, _ in preview(db, patient)}
    if not set(include) <= set(related):
        raise ValueError("That record does not share an email or phone with this patient")
    people = [patient, *(related[i] for i in include)]
    for p in people:
        _anonymise_one(db, p, user_email)

    tid = patient.tenant_id
    # Raw platform deliveries name patients in ways that cannot be matched reliably: all of the clinic's are cleared.
    # The nightly sync reads the same records again from the platform.
    db.execute(update(IngestEvent).where(IngestEvent.tenant_id == tid, IngestEvent.pipe == "webhook",
                                         IngestEvent.status == "failed").values(status="ignored"))
    db.execute(update(IngestEvent).where(IngestEvent.tenant_id == tid, IngestEvent.pipe == "webhook")
               .values(payload={}, error=None))
    db.execute(delete(Translation).where(Translation.tenant_id == tid))  # a cache keyed by text: made again when needed
    db.execute(update(Connection).where(Connection.tenant_id == tid).values(last_error=None))
    db.flush()
    return [p.id for p in people]


def _anonymise_one(db: Session, p: patients.Patient, user_email: str) -> None:
    now = datetime.now(timezone.utc)
    patients.remember_erased(db, p)

    actions = list(db.scalars(select(Action).where(Action.tenant_id == p.tenant_id, Action.patient_id == p.id)
                              .with_for_update()))
    for a in actions:
        if a.status in _NOT_SENT:
            a.status, a.completed_at = "withdrawn", now
        if a.status == "failed":
            a.block_reason = None  # may quote the provider, number included
        if a.skip_reason is not None and a.restored_at is None:
            a.restored_at = now  # off the Skipped list
        a.context, a.reason, a.action_text, a.meta = "", "", "", {}
        a.draft_subject, a.draft_body, a.call_script, a.drafts = None, None, None, {}
    if actions:
        db.execute(update(Outbox).where(Outbox.action_id.in_([a.id for a in actions]))
                   .values(status="dispatched", last_error=None))
        # Wording staff shared with the platform was written to this person. What they decided, and why, stays.
        db.execute(update(MessageFeedback).where(MessageFeedback.action_id.in_([a.id for a in actions]))
                   .values(subject=None, body=None))

    db.execute(update(Message).where(Message.tenant_id == p.tenant_id, Message.patient_id == p.id)
               .values(body="", subject=None, error=None, provider_message_id=None))
    # Some ids are built from the client's email, phone or name (a file with no id column).
    for model in (patients.Appointment, patients.PatientPackage):
        for row in db.scalars(select(model).where(model.tenant_id == p.tenant_id, model.patient_id == p.id)):
            row.external_id = f"erased:{row.id}"
    db.execute(delete(NurtureJourney).where(NurtureJourney.tenant_id == p.tenant_id, NurtureJourney.patient_id == p.id))

    patients.wipe_identity(db, p, user_email)
    audit.record(db, p.tenant_id, "anonymised", "Patient anonymised", actor_type="user", actor_id=user_email,
                 patient_id=p.id)
