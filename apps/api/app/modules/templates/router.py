"""Avishkar's template pool (/admin). Clinics have no endpoint here: they only ever see finished messages."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import current_admin
from app.modules import actions, ai_agent
from app.modules.ai_agent import Channel, Language, Purpose
from app.modules.templates import service
from app.modules.templates.models import MessageTemplate, TemplateJob

router = APIRouter(prefix="/admin/templates", tags=["templates"], dependencies=[Depends(current_admin)])
Status = Literal["in_review", "approved", "rejected", "retired"]


class SegmentBody(BaseModel):
    purpose: Purpose
    channel: Channel
    language: Language
    level: int = Field(ge=1, le=5)
    segment_key: str = Field(max_length=80)


class GenerateBody(SegmentBody):
    booking_link: bool = False


class CreateBody(SegmentBody):
    subject: str | None = Field(None, max_length=200)
    body: str = Field(max_length=2000)


class EditBody(BaseModel):
    subject: str | None = Field(None, max_length=200)
    body: str = Field(max_length=2000)


class RejectBody(BaseModel):
    reason: str = Field(max_length=300)


def _do(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except LookupError:
        raise HTTPException(404, "Template not found") from None
    except service.TemplateError as exc:
        raise HTTPException(409, str(exc)) from None


def _write_again(db: Session, ids: list[uuid.UUID]) -> None:
    db.commit()  # the worker must see the cards before it is asked to write them
    actions.request_analysis(ids, again=True)


def _out(t: MessageTemplate, sent: int = 0) -> dict:
    return {"id": str(t.id), "version": t.version, "variant": t.variant, "purpose": t.purpose, "channel": t.channel,
            "language": t.language, "level": t.level, "segment_key": t.segment_key, "subject": t.subject, "body": t.body,
            "required_slots": t.required_slots, "tags": t.tags, "status": t.status, "source": t.source, "created_by": t.created_by,
            "created_at": t.created_at.isoformat(), "reviewed_by": t.reviewed_by,
            "reviewed_at": t.reviewed_at.isoformat() if t.reviewed_at else None, "reject_reason": t.reject_reason, "sent": sent}


def _job(j: TemplateJob) -> dict:
    return {"id": str(j.id), "level": j.level, "segment_key": j.segment_key, "prompt": j.prompt, "model": j.model, "status": j.status,
            "kept": j.kept, "dropped": j.dropped, "created_by": j.created_by, "created_at": j.created_at.isoformat()}


@router.get("")
def list_templates(status: Status | None = None, db: Session = Depends(get_db)):
    rows = service.list_templates(db, status)
    sent = service.used_counts(db, [t.id for t in rows])
    return {"templates": [_out(t, sent.get(t.id, 0)) for t in rows], "counts": service.status_counts(db),
            "waiting_cards": service.waiting_cards(db), "ai_on": ai_agent.ai_on(patient_data=False)}


@router.get("/coverage")
def coverage(purpose: Purpose = "reactivation", db: Session = Depends(get_db)):
    return {"rows": service.coverage(db, purpose), "own_templates_from": service.OWN_TEMPLATES_FROM,
            "jobs": [_job(j) for j in service.recent_jobs(db)]}


@router.post("/starters")
def starters(admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    return {"added": service.add_starters(db, admin)}


@router.post("/generate")
def generate(body: GenerateBody, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    """Ask the AI for drafts for one segment. Only the category leaves our system."""
    return _job(_do(service.generate, db, purpose=body.purpose, channel=body.channel, language=body.language, level=body.level,
                    key=body.segment_key, by=admin, booking_link=body.booking_link))


@router.post("", status_code=201)
def create(body: CreateBody, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    return _out(_do(service.create, db, purpose=body.purpose, channel=body.channel, language=body.language, level=body.level,
                    key=body.segment_key, subject=body.subject, body=body.body, by=admin))


@router.post("/{template_id}/approve")
def approve(template_id: uuid.UUID, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    ids = _do(service.approve, db, template_id, admin)
    _write_again(db, ids)
    return {"ok": True, "cards_written_again": len(ids)}


@router.post("/{template_id}/reject")
def reject(template_id: uuid.UUID, body: RejectBody, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    _do(service.reject, db, template_id, body.reason, admin)
    return {"ok": True}


@router.post("/{template_id}/edit")
def edit(template_id: uuid.UUID, body: EditBody, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    return _out(_do(service.edit, db, template_id, subject=body.subject, body=body.body, by=admin))


@router.post("/{template_id}/retire")
def retire(template_id: uuid.UUID, db: Session = Depends(get_db)):
    ids = _do(service.retire, db, template_id)
    _write_again(db, ids)
    return {"ok": True, "cards_written_again": len(ids)}
