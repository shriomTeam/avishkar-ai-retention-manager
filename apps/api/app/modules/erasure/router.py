import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import patients
from app.modules.erasure import service

router = APIRouter(prefix="/patients", tags=["erasure"])


class AnonymiseBody(BaseModel):
    confirm: bool = False


def _patient(db: Session, p: Principal, patient_id: uuid.UUID) -> patients.Patient:
    patient = patients.get_patient(db, p.tenant_id, patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found")
    if patient.anonymised_at is not None:
        raise HTTPException(409, "This patient is already anonymised")
    return patient


@router.get("/{patient_id}/anonymise")
def preview(patient_id: uuid.UUID, p: Principal = Depends(require(perm.PATIENTS_ANONYMISE)), db: Session = Depends(get_db)):
    """What the confirmation step shows."""
    same, shared = service.preview(db, _patient(db, p, patient_id))
    names = lambda rows: [{"id": str(r.id), "name": r.full_name} for r in rows]  # noqa: E731
    return {"same_person": names(same), "shares_contact": names(shared)}


@router.post("/{patient_id}/anonymise")
def anonymise(patient_id: uuid.UUID, body: AnonymiseBody, p: Principal = Depends(require(perm.PATIENTS_ANONYMISE)),
              db: Session = Depends(get_db)):
    patient = _patient(db, p, patient_id)
    if not body.confirm:
        raise HTTPException(422, "Confirm that the patient is to be anonymised. This cannot be undone.")
    return {"anonymised": [str(i) for i in service.anonymise(db, patient, p.email)]}
