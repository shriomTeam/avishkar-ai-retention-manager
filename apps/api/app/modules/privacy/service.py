"""Each module owns its own data. This one asks each of them in turn."""

import re

from sqlalchemy.orm import Session

from app.modules import actions, audit, nurture, outreach, patients, sync, translation


def export(db: Session, patient) -> dict:
    tenant_id = patient.tenant_id
    names = {patient.id: patient.full_name}
    return {
        **patients.export(db, patient),
        "messages": outreach.export_messages(db, tenant_id, patient.id),
        "cards": actions.export_patient(db, tenant_id, patient.id),
        "follow_up_cycles": nurture.export_patient(db, tenant_id, patient.id),
        "activity_log": [{"at": e.ts, "what": audit.summary_text(e, names), "by": e.actor_id or e.actor_type}
                         for e in audit.for_patient(db, tenant_id, patient.id)],
    }


def erase(db: Session, patient, by: str) -> None:
    """All in the caller's transaction: it happens completely or not at all."""
    tenant_id = patient.tenant_id
    digits = re.sub(r"\D", "", patient.phone or "")[-10:]
    identifiers = [patient.external_id, patient.email or "", patient.phone or "", digits]
    outreach.erase_messages(db, tenant_id, patient.id)
    actions.erase_patient(db, tenant_id, patient.id)
    nurture.erase_patient(db, tenant_id, patient.id)
    sync.scrub_stored_events(db, tenant_id, identifiers)
    translation.clear(db, tenant_id)
    patients.erase(db, patient, by)
