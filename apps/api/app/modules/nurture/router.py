"""Nurture page: service intervals, the workflow and every client's cycle. Client files are imported once, through
the shared upload (POST /connections/csv/{provider}), which also refreshes Nurture."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import actions, audit
from app.modules.nurture import service
from app.modules.tenancy import get_tenant

router = APIRouter(prefix="/nurture", tags=["nurture"])


def _handle(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.NurtureError as exc:
        raise HTTPException(400, str(exc)) from None
    except LookupError:
        raise HTTPException(404, "Not found") from None


@router.get("")
def page(stage: str | None = None, p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    if stage not in (None, "action", "today", *service.STAGES):
        raise HTTPException(400, "Unknown stage")
    return service.overview(db, get_tenant(db, p.tenant_id), stage)


@router.post("/run")
def run(p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    """Create today's steps now (the daily job does the same). The AI writes each draft; staff approve them."""
    ids = service.run_nurture(db, get_tenant(db, p.tenant_id))
    db.commit()
    actions.request_analysis(ids)  # after the commit, so the worker sees the rows
    return {"created": len(ids)}


@router.get("/services")
def services(p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    return {"services": service.list_services(db, p.tenant_id)}


class ServiceUpdate(BaseModel):
    interval_days: int | None = Field(default=None, ge=1, le=730)
    no_reminder: bool = False  # sets interval_days to None
    family: str | None = None
    is_addon: bool | None = None
    enabled: bool | None = None


@router.put("/services/{service_id}")
def update_service(service_id: uuid.UUID, body: ServiceUpdate, p: Principal = Depends(require(perm.TEMPLATES_MANAGE)),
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
def suggest(p: Principal = Depends(require(perm.TEMPLATES_MANAGE)), db: Session = Depends(get_db)):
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
    daily_limit: int | None = None


@router.put("/workflow")
def save_workflow(body: WorkflowBody, p: Principal = Depends(require(perm.TEMPLATES_MANAGE)), db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    cfg = _handle(service.save_workflow, db, tenant, body.model_dump(exclude_none=True))
    service.refresh_journeys(db, tenant)
    audit.record(db, p.tenant_id, "nurture_workflow_changed", f"{p.email} changed the nurture workflow",
                 actor_type="user", actor_id=p.email, meta=cfg)
    return cfg


class PauseBody(BaseModel):
    paused: bool


@router.post("/journeys/{journey_id}/prepare")
def prepare(journey_id: uuid.UUID, p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    """The card's Prepare button: create this client's next step now (message or call), as a draft to approve."""
    ids = service.run_nurture(db, get_tenant(db, p.tenant_id), only=journey_id)
    if not ids:
        raise HTTPException(409, "Nothing left to prepare for this client: every step is done, or the cycle is paused or ended")
    db.commit()
    actions.request_analysis(ids)  # after the commit, so the worker sees the row
    return {"created": len(ids)}


@router.post("/journeys/{journey_id}/pause")
def pause(journey_id: uuid.UUID, body: PauseBody, p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    _handle(service.set_paused, db, get_tenant(db, p.tenant_id), journey_id, body.paused)
    return {"ok": True}
