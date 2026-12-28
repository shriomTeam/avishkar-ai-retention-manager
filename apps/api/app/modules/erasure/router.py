import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import audit, patients
from app.modules.erasure import service

router = APIRouter(prefix="/patients", tags=["erasure"])


class AnonymiseBody(BaseModel):
    confirm: bool = False
    include: list[uuid.UUID] = Field(default_factory=list, max_length=100)  # other records ticked


def _patient(db: Session, p: Principal, patient_id: uuid.UUID) -> patients.Patient:
    patient = patients.get_patient(db, p.tenant_id, patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found")
    if patient.anonymised_at is not None:
        raise HTTPException(409, "This patient is already anonymised")
    return patient


@router.get("/{patient_id}/data")
def download(patient_id: uuid.UUID, p: Principal = Depends(require(perm.PATIENTS_EXPORT)), db: Session = Depends(get_db)):
    patient = _patient(db, p, patient_id)
    body = json.dumps(jsonable_encoder(service.export(db, patient)), indent=2, ensure_ascii=False)
    audit.record(db, p.tenant_id, "data_downloaded", "Patient data downloaded", actor_type="user", actor_id=p.email,
                 patient_id=patient.id)
    db.commit()
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="patient-{patient.id}.json"'})


@router.get("/{patient_id}/anonymise")
def preview(patient_id: uuid.UUID, p: Principal = Depends(require(perm.PATIENTS_ANONYMISE)), db: Session = Depends(get_db)):
    """What the confirmation step shows: this record and the others that share its email or phone."""
    patient = _patient(db, p, patient_id)
    def row(r):
        return {"id": str(r.id), "name": r.full_name, "email": r.email, "phone": r.phone}
    return {"patient": row(patient),
            "records": [{**row(r), "suggested": suggested} for r, suggested in service.preview(db, patient)]}


@router.post("/{patient_id}/anonymise")
def anonymise(patient_id: uuid.UUID, body: AnonymiseBody, p: Principal = Depends(require(perm.PATIENTS_ANONYMISE)),
              db: Session = Depends(get_db)):
    patient = _patient(db, p, patient_id)
    if not body.confirm:
        raise HTTPException(422, "Confirm that the patient is to be anonymised. This cannot be undone.")
    try:
        done = service.anonymise(db, patient, p.email, set(body.include))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"anonymised": [str(i) for i in done]}
