import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import audit, patients
from app.modules.privacy import service

router = APIRouter(prefix="/privacy", tags=["privacy"])


def _patient(db: Session, p: Principal, patient_id: uuid.UUID):
    patient = patients.get_patient(db, p.tenant_id, patient_id)
    if patient is None or patient.erased_at is not None:
        raise HTTPException(404, "Patient not found")
    return patient


def _brief(x) -> dict:
    return {"id": str(x.id), "name": x.full_name, "email": x.email, "phone": x.phone}


@router.get("/patients")
def find(q: str = Query(min_length=2, max_length=100), p: Principal = Depends(require(perm.PATIENT_DATA)),
         db: Session = Depends(get_db)):
    return [_brief(x) for x in patients.search(db, p.tenant_id, q)]


@router.get("/patients/{patient_id}/data")
def download(patient_id: uuid.UUID, p: Principal = Depends(require(perm.PATIENT_DATA)), db: Session = Depends(get_db)):
    patient = _patient(db, p, patient_id)
    body = json.dumps(jsonable_encoder(service.export(db, patient)), indent=2, ensure_ascii=False)
    audit.record(db, p.tenant_id, "patient_data_downloaded", f"{audit.PATIENT} - data downloaded", actor_type="user",
                 actor_id=p.email, patient_id=patient.id)
    db.commit()
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="patient-{patient.id}.json"'})


class EraseBody(BaseModel):
    confirm_name: str = Field(max_length=250)


@router.post("/patients/{patient_id}/erase")
def erase(patient_id: uuid.UUID, body: EraseBody, p: Principal = Depends(require(perm.PATIENT_DATA)),
          db: Session = Depends(get_db)):
    """Cannot be undone, so the owner types the patient's name."""
    patient = _patient(db, p, patient_id)
    if " ".join(body.confirm_name.split()).casefold() != " ".join(patient.full_name.split()).casefold():
        raise HTTPException(422, "Type the patient's name exactly to delete their data")
    others = [_brief(x) for x in patients.same_contact(db, patient)]
    service.erase(db, patient, p.email)
    audit.record(db, p.tenant_id, "patient_data_deleted", f"{audit.PATIENT} - personal data deleted", actor_type="user",
                 actor_id=p.email, patient_id=patient.id)
    db.commit()
    return {"ok": True, "same_contact": others}
