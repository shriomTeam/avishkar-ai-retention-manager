"""Anonymising removes who the person is and what was written to or by them. It keeps what happened: dates,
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


def preview(db: Session, patient: patients.Patient) -> tuple[list[patients.Patient], list[patients.Patient]]:
    """(other records of the same person, records of other names that share an email or phone).
    The same person: same name, and the same email or phone. They are anonymised together."""
    same, shared = {patient.id: patient}, {}
    todo = [patient]
    while todo:
        p = todo.pop()
        by = []
        if p.email:
            by.append(func.lower(patients.Patient.email) == p.email.lower())
        if p.phone:
            by.append(patients.Patient.phone == p.phone)
        if not by:
            continue
        for other in db.scalars(select(patients.Patient).where(
                patients.Patient.tenant_id == p.tenant_id, patients.Patient.anonymised_at.is_(None), or_(*by))):
            if other.id in same:
                continue
            name = patients.name_key(other.first_name, other.last_name)
            if name and name == patients.name_key(p.first_name, p.last_name):
                same[other.id] = other
                shared.pop(other.id, None)
                todo.append(other)
            else:
                shared[other.id] = other
    del same[patient.id]
    return list(same.values()), list(shared.values())


def anonymise(db: Session, patient: patients.Patient, user_email: str) -> list[uuid.UUID]:
    """Anonymise the patient and the other records of the same person. Cannot be undone. Returns their ids."""
    same, _ = preview(db, patient)
    people = [patient, *same]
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
