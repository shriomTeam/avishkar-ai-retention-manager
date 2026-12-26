"""A patient's own requests: a copy of their data, or its deletion."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.modules.patients import consent
from app.modules.patients.models import Appointment, Patient, PatientPackage, Sale, Suppression

ERASED = "erased"  # the segment of an erased record: no list or rule picks it up
PROFILE = ("first_name", "last_name", "email", "phone", "gender", "source", "external_id", "sms_opt_in", "email_opt_in",
           "sms_opted_out_at", "email_opted_out_at", "visit_count", "last_visit_at", "next_appt_at", "ltv",
           "main_treatment", "primary_provider", "segment", "created_at")


def _row(obj, names) -> dict:
    return {n: getattr(obj, n) for n in names}


def search(db: Session, tenant_id: uuid.UUID, text: str, limit: int = 20) -> list[Patient]:
    """Any patient of the clinic by name, email or phone, whatever list they are on."""
    term = text.strip()
    if len(term) < 2:
        return []
    like = "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    full = func.concat(Patient.first_name, " ", Patient.last_name)
    return list(db.scalars(select(Patient).where(
        Patient.tenant_id == tenant_id, Patient.erased_at.is_(None),
        or_(full.ilike(like), Patient.email.ilike(like), Patient.phone.ilike(like))
    ).order_by(Patient.last_name, Patient.first_name, Patient.id).limit(limit)))


def same_contact(db: Session, patient: Patient) -> list[Patient]:
    """Other records of the clinic with the same number or address: the same person twice, or their family."""
    matches = []
    if patient.phone:
        matches.append(Patient.phone == patient.phone)
    if patient.email:
        matches.append(func.lower(Patient.email) == patient.email.lower())
    if not matches:
        return []
    return list(db.scalars(select(Patient).where(
        Patient.tenant_id == patient.tenant_id, Patient.id != patient.id, Patient.erased_at.is_(None), or_(*matches))))


def export(db: Session, patient: Patient) -> dict:
    def rows(model, names):
        return [_row(r, names) for r in db.scalars(select(model).where(
            model.tenant_id == patient.tenant_id, model.patient_id == patient.id))]

    return {
        "profile": _row(patient, PROFILE),
        "appointments": rows(Appointment, ("service_name", "provider_name", "start_at", "status", "price")),
        "purchases": rows(Sale, ("number", "sold_at", "total", "status", "lines")),
        "packages": rows(PatientPackage, ("kind", "name", "sessions_remaining", "expires_at", "active")),
        "do_not_contact": rows(Suppression, ("reason", "created_at", "lifted_at")),
        "permission_history": [_row(e, ("channel", "granted", "source", "created_at"))
                               for e in consent.history(db, patient.tenant_id, patient.id)],
    }


def erase(db: Session, patient: Patient, by: str) -> None:
    """Remove who the person is. Visits and amounts stay, with no name, so the clinic's totals stay right."""
    now = datetime.now(timezone.utc)
    shared = same_contact(db, patient)
    # Keep the clinic from messaging this person if a file adds them again. A number or address that someone else
    # also uses is left alone: listing it would silence that other patient too.
    for channel, (field, _, _) in consent.FIELDS.items():
        address = getattr(patient, field)
        others = [o for o in shared if getattr(o, field) and getattr(o, field).lower() == (address or "").lower()]
        if address and not others:
            consent.opt_out(db, patient.tenant_id, channel, address, "erasure", patient)
    if not db.scalar(select(Suppression.id).where(Suppression.patient_id == patient.id, Suppression.reason == "erasure")):
        db.add(Suppression(tenant_id=patient.tenant_id, patient_id=patient.id, reason="erasure", created_by=by))
    patient.first_name, patient.last_name = "Deleted", "patient"
    patient.email = patient.phone = patient.gender = None
    patient.sms_opt_in = patient.email_opt_in = False
    patient.segment, patient.risk_score, patient.risk_level = ERASED, 0, None
    patient.signals, patient.predicted_lapse_days = [], None
    patient.next_appt_at = None
    patient.erased_at = now
    db.flush()
