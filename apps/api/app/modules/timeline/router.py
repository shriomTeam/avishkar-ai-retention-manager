import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import outreach, patients
from app.modules.timeline import service

router = APIRouter(prefix="/patients", tags=["timeline"])


class SentimentBody(BaseModel):
    sentiment: str


class ChannelBody(BaseModel):
    channel: str


@router.get("/{patient_id}/timeline")
def get_timeline(patient_id: uuid.UUID, p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    patient = service.patient_of(db, p.tenant_id, patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found")
    return service.timeline(db, patient)


def _change(work) -> dict:
    try:
        work()
    except LookupError:
        raise HTTPException(404, "Not found") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"ok": True}


@router.put("/{patient_id}/replies/{message_id}/sentiment")
def correct_sentiment(patient_id: uuid.UUID, message_id: uuid.UUID, body: SentimentBody,
                      p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    return _change(lambda: outreach.set_sentiment(db, p.tenant_id, patient_id, message_id, body.sentiment, p.email))


@router.put("/{patient_id}/appointments/{appointment_id}/booking-channel")
def set_booking_channel(patient_id: uuid.UUID, appointment_id: uuid.UUID, body: ChannelBody,
                        p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    return _change(lambda: patients.set_booking_channel(db, p.tenant_id, patient_id, appointment_id, body.channel, p.email))
