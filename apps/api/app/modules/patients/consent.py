"""Permission to message a patient: the flags on the patient, the opt-out list and the history.

Every change goes through here (or through `sync_record`, which upsert_patient calls), so the three stay in step.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.fingerprint import fingerprint
from app.modules import audit
from app.modules.patients.models import ConsentEvent, OptOut, Patient

# channel: (where the address is, the permission flag, when the person opted out)
FIELDS = {"sms": ("phone", "sms_opt_in", "sms_opted_out_at"), "email": ("email", "email_opt_in", "email_opted_out_at"),
          "whatsapp": ("phone", "whatsapp_opt_in", "whatsapp_opted_out_at")}
# WhatsApp marketing only, switched off by the person inside WhatsApp (Meta 131050). Not a channel of its own: it has no
# flag on the patient, only an entry on the opt-out list under the phone number, so utility messages still go out.
WA_OFFERS = "wa_promo"


def listed(db: Session, tenant_id: uuid.UUID, channel: str, address: str | None) -> OptOut | None:
    if not address:
        return None
    return db.scalar(select(OptOut).where(OptOut.tenant_id == tenant_id, OptOut.channel == channel,
                                          OptOut.fingerprint == fingerprint(channel, address), OptOut.lifted_at.is_(None)))


def listed_among(db: Session, tenant_id: uuid.UUID, channel: str, addresses) -> set[str]:
    """Which of these numbers or addresses are on the opt-out list, in one query. For a whole list of patients."""
    prints = {a: fingerprint(channel, a) for a in addresses if a}
    if not prints:
        return set()
    found = set(db.scalars(select(OptOut.fingerprint).where(
        OptOut.tenant_id == tenant_id, OptOut.channel == channel, OptOut.lifted_at.is_(None),
        OptOut.fingerprint.in_(prints.values()))))
    return {a for a, f in prints.items() if f in found}


def record(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID | None, channel: str, granted: bool, source: str) -> None:
    db.add(ConsentEvent(tenant_id=tenant_id, patient_id=patient_id, channel=channel, granted=granted, source=source[:32],
                        actor=db.info.get("actor", "")))


def history(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> list[ConsentEvent]:
    return list(db.scalars(select(ConsentEvent).where(
        ConsentEvent.tenant_id == tenant_id, ConsentEvent.patient_id == patient_id).order_by(ConsentEvent.id.desc())))


def _sharing(db: Session, tenant_id: uuid.UUID, channel: str, address: str | None) -> list[Patient]:
    """Every patient of the clinic with this number or address."""
    if not address:
        return []
    column = func.lower(Patient.email) if channel == "email" else Patient.phone
    value = address.strip().lower() if channel == "email" else address
    return list(db.scalars(select(Patient).where(Patient.tenant_id == tenant_id, column == value)))


def opt_out(db: Session, tenant_id: uuid.UUID, channel: str, address: str | None, source: str,
            patient: Patient | None = None) -> None:
    """The person said stop. Safe to repeat. Works for a number nobody has yet."""
    _, flag, out_at = FIELDS[channel]
    now = datetime.now(timezone.utc)
    if address:
        db.execute(insert(OptOut).values(tenant_id=tenant_id, channel=channel, fingerprint=fingerprint(channel, address),
                                         source=source, created_at=now)
                   .on_conflict_do_nothing(index_elements=["tenant_id", "channel", "fingerprint"],
                                           index_where=OptOut.lifted_at.is_(None)))
    people = {p.id: p for p in _sharing(db, tenant_id, channel, address)}
    if patient is not None:
        people[patient.id] = patient
    for p in people.values():
        if getattr(p, out_at) is None:
            setattr(p, flag, False)
            setattr(p, out_at, now)
            record(db, tenant_id, p.id, channel, False, source)
            audit.history(db, tenant_id, p.id, "opt_out", meta={"channel": channel})
    if not people:
        record(db, tenant_id, None, channel, False, source)
    db.flush()


def flags(patient: Patient) -> dict[str, bool | None]:
    """What the patient record allows, for `sync_record` to compare with. Only WhatsApp knows "never asked" (None)."""
    return {c: getattr(patient, flag) if c == "whatsapp" else bool(getattr(patient, flag)) for c, (_, flag, _) in FIELDS.items()}


def agree(db: Session, patient: Patient, channel: str, source: str) -> bool:
    """Staff write down a yes the patient gave them. False when the person has said stop: only they can take that back."""
    address_field, flag, out_at = FIELDS[channel]
    db.refresh(patient, with_for_update=True)  # a STOP that arrives in the same moment wins
    if getattr(patient, out_at) is not None or listed(db, patient.tenant_id, channel, getattr(patient, address_field)):
        return False
    if getattr(patient, flag) is not True:
        setattr(patient, flag, True)
        record(db, patient.tenant_id, patient.id, channel, True, source)
        audit.history(db, patient.tenant_id, patient.id, "record_changed",
                      meta={"via": "staff", "fields": [], "consent_on": [channel], "consent_off": []})
        db.flush()
    return True


def lift(db: Session, tenant_id: uuid.UUID, channel: str, address: str | None) -> None:
    entry = listed(db, tenant_id, channel, address)
    if entry:
        entry.lifted_at = datetime.now(timezone.utc)
        db.flush()


def opt_in(db: Session, patient: Patient, channel: str, source: str) -> None:
    """The person asked for messages again. Others who share the address lose the opt-out, but gain no permission."""
    address_field, flag, out_at = FIELDS[channel]
    address = getattr(patient, address_field)
    lift(db, patient.tenant_id, channel, address)
    if channel == "whatsapp":  # START asks for messages again, offers included
        allow_offers(db, patient, source)
    if getattr(patient, out_at) is not None:  # the timeline shows a change, not a repeat
        audit.history(db, patient.tenant_id, patient.id, "opt_in", meta={"channel": channel})
    for p in _sharing(db, patient.tenant_id, channel, address):
        if channel == "whatsapp" and getattr(p, out_at) is not None:
            setattr(p, flag, None)  # the STOP was not their own "no"
        setattr(p, out_at, None)
    setattr(patient, out_at, None)
    setattr(patient, flag, True)
    record(db, patient.tenant_id, patient.id, channel, True, source)
    db.flush()


def stop_offers(db: Session, patient: Patient, source: str) -> bool:
    """The person wants no more WhatsApp marketing. Returns whether that is new."""
    if not patient.phone or listed(db, patient.tenant_id, WA_OFFERS, patient.phone):
        return False
    db.execute(insert(OptOut).values(tenant_id=patient.tenant_id, channel=WA_OFFERS,
                                     fingerprint=fingerprint(WA_OFFERS, patient.phone), source=source,
                                     created_at=datetime.now(timezone.utc))
               .on_conflict_do_nothing(index_elements=["tenant_id", "channel", "fingerprint"],
                                       index_where=OptOut.lifted_at.is_(None)))
    record(db, patient.tenant_id, patient.id, WA_OFFERS, False, source)
    audit.history(db, patient.tenant_id, patient.id, "opt_out", meta={"channel": WA_OFFERS})
    db.flush()
    return True


def allow_offers(db: Session, patient: Patient, source: str) -> bool:
    """The person asked for offers again. Returns whether they were stopped. A STOP is not touched."""
    if not listed(db, patient.tenant_id, WA_OFFERS, patient.phone):
        return False
    lift(db, patient.tenant_id, WA_OFFERS, patient.phone)
    record(db, patient.tenant_id, patient.id, WA_OFFERS, True, source)
    audit.history(db, patient.tenant_id, patient.id, "opt_in", meta={"channel": WA_OFFERS})
    db.flush()
    return True


def sync_record(db: Session, patient: Patient, before: dict[str, bool | None]) -> None:
    """After an import or a sync wrote a patient: apply the opt-out list, then note what changed."""
    after = flags(patient)
    for channel, (address_field, flag, out_at) in FIELDS.items():
        entry = listed(db, patient.tenant_id, channel, getattr(patient, address_field))
        if entry and getattr(patient, out_at) is None:
            setattr(patient, flag, False)
            setattr(patient, out_at, entry.created_at)
            record(db, patient.tenant_id, patient.id, channel, False, "opt_out_list")
        elif after[channel] != before[channel]:
            record(db, patient.tenant_id, patient.id, channel, bool(after[channel]), patient.source)
    db.flush()
