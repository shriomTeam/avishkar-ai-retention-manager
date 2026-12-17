"""Nurture page: import a client file, set service intervals and the workflow, see every client's cycle."""

import json
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import Principal, current_principal, require_owner
from app.modules import actions, audit
from app.modules.nurture import service
from app.modules.tenancy import get_tenant

router = APIRouter(prefix="/nurture", tags=["nurture"])
MAX_BYTES = 20 * 1024 * 1024


async def _read(file: UploadFile) -> bytes:
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 20 MB; split it")
    if not data.strip():
        raise HTTPException(400, "The file is empty")
    return data


def _handle(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.NurtureError as exc:
        raise HTTPException(400, str(exc)) from None
    except LookupError:
        raise HTTPException(404, "Not found") from None


@router.get("")
def page(stage: str | None = None, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    if stage not in (None, "action", *service.STAGES):
        raise HTTPException(400, "Unknown stage")
    return service.overview(db, get_tenant(db, p.tenant_id), stage)


@router.post("/preview")
async def preview(file: UploadFile = File(...), sheet: str | None = Form(None),
                  p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    """Read the file and suggest a mapping. Nothing is saved."""
    data = await _read(file)
    return _handle(service.preview_file, db, get_tenant(db, p.tenant_id), data, file.filename or "", sheet or None)


@router.post("/import")
async def import_file(file: UploadFile = File(...), mapping: str = Form(...), sheet: str | None = Form(None),
                      consent: bool = Form(False), p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    data = await _read(file)
    try:
        m = json.loads(mapping)
        assert isinstance(m, dict)
    except (ValueError, AssertionError):
        raise HTTPException(400, "The column mapping is not valid") from None
    return _handle(service.import_file, db, get_tenant(db, p.tenant_id), data, file.filename or "", sheet=sheet or None,
                   mapping=m, consent=consent, user_email=p.email)


@router.post("/run")
def run(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Create today's steps now (the daily job does the same). The AI writes each draft; staff approve them."""
    ids = service.run_nurture(db, get_tenant(db, p.tenant_id))
    db.commit()
    actions.request_analysis(ids)  # after the commit, so the worker sees the rows
    return {"created": len(ids)}


@router.get("/services")
def services(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return {"services": service.list_services(db, p.tenant_id)}


class ServiceUpdate(BaseModel):
    interval_days: int | None = Field(default=None, ge=1, le=730)
    no_reminder: bool = False  # sets interval_days to None
    family: str | None = None
    is_addon: bool | None = None
    enabled: bool | None = None


@router.put("/services/{service_id}")
def update_service(service_id: uuid.UUID, body: ServiceUpdate, p: Principal = Depends(require_owner),
                   db: Session = Depends(get_db)):
    values = body.model_dump(exclude_unset=True)
    if values.pop("no_reminder", False):
        values["interval_days"] = None
    row = _handle(service.update_service, db, get_tenant(db, p.tenant_id), service_id, values)
    audit.record(db, p.tenant_id, "nurture_service_changed",
                 f"{p.email} changed the nurture settings of {row['name'][:80]}", actor_type="user", actor_id=p.email,
                 meta={k: v for k, v in values.items()})
    return row


@router.post("/services/suggest")
def suggest(p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    """Ask the AI again for every interval staff did not set by hand."""
    return service.suggest_again(db, get_tenant(db, p.tenant_id))


class StepBody(BaseModel):
    id: str | None = Field(default=None, max_length=40)
    name: str = Field(max_length=60)
    anchor: str
    days: int
    action: str
    enabled: bool = True
    instructions: str = Field(default="", max_length=400)


class WorkflowBody(BaseModel):
    steps: list[StepBody] | None = Field(default=None, max_length=10)
    lapse_days_after: int | None = None
    daily_limit: int | None = None


@router.put("/workflow")
def save_workflow(body: WorkflowBody, p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    cfg = _handle(service.save_workflow, db, tenant, body.model_dump(exclude_none=True))
    service.refresh_journeys(db, tenant)
    audit.record(db, p.tenant_id, "nurture_workflow_changed", f"{p.email} changed the nurture workflow",
                 actor_type="user", actor_id=p.email, meta=cfg)
    return cfg


class PauseBody(BaseModel):
    paused: bool


@router.post("/journeys/{journey_id}/pause")
def pause(journey_id: uuid.UUID, body: PauseBody, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    _handle(service.set_paused, db, get_tenant(db, p.tenant_id), journey_id, body.paused)
    return {"ok": True}
