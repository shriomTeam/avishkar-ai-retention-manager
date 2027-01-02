"""One clinic's criteria and messages, managed by a platform admin. The clinic itself has no page for them: its people approve
or change the finished message on each patient card, and what they did comes back here as feedback."""

import uuid
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import current_admin
from app.modules import actions, ai_agent, audit, patients
from app.modules.ai_agent import Category, Channel, LapseWindow, Purpose, Treatment, VisitTier
from app.modules.templates import segments, service
from app.modules.templates.models import MessageTemplate, TemplateCriteria, TemplateJob
from app.modules.tenancy import get_tenant, tenant_lang

router = APIRouter(prefix="/admin/clinics/{clinic_id}/templates", tags=["templates"])


@dataclass(frozen=True)
class Scope:
    """The admin who is signed in, and the one clinic in the address. Every query below is limited to that clinic."""

    tenant_id: uuid.UUID
    email: str


def scope(clinic_id: uuid.UUID, admin: str = Depends(current_admin), db: Session = Depends(get_db)) -> Scope:
    try:
        return Scope(get_tenant(db, clinic_id).id, admin)
    except LookupError:
        raise HTTPException(404, "Clinic not found") from None


OwnId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{10}$")]  # one of the clinic's own names, see segments.own_id


class Choices(BaseModel):
    """Which patients. Fixed choices only: there is nowhere to type anything about a person."""

    model_config = ConfigDict(extra="forbid")

    purpose: Purpose
    treatment: Treatment | None = None
    category: Category | None = None
    lapse_window: LapseWindow | None = None
    visit_tier: VisitTier | None = None
    injector: bool = False
    service: OwnId | None = None
    group: OwnId | None = None
    staff: OwnId | None = None
    gender: Literal["f", "m"] | None = None
    spend: int | None = Field(None, ge=1, le=segments.MAX_SPEND)  # at least this much in total
    missed: bool = False
    when: Literal["weekday", "evening", "weekend"] | None = None


class CriteriaBody(Choices):
    name: str = Field("", max_length=80)  # for the admin's own use: never sent to the AI or to a patient


class GroupBody(BaseModel):
    group: str = Field(max_length=160)


class NameBody(BaseModel):
    name: str = Field("", max_length=80)


class GenerateBody(BaseModel):
    channel: Channel
    count: int = Field(2, ge=1, le=3)
    booking_link: bool = False


class CreateBody(BaseModel):
    channel: Channel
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
        raise HTTPException(404, "Message not found") from None
    except service.TemplateError as exc:
        raise HTTPException(409, str(exc)) from None


def _write_again(db: Session, ids: list[uuid.UUID]) -> None:
    db.commit()  # the worker must see the cards before it is asked to write them
    actions.request_analysis(ids, again=True)


def _log(db: Session, p: Scope, what: str) -> None:
    audit.record(db, p.tenant_id, "message_template", f"Avishkar {what}", actor_type="user", actor_id=service.ADMIN + p.email)


def _where(db: Session, t: MessageTemplate) -> str:
    """Which message, for the audit log."""
    kind = {"email": "an email message", "whatsapp": "a WhatsApp message", "call": "a call script"}.get(t.channel, "a text message")
    return (f"{kind} ({t.purpose}, "
            f"{service.readable(db, t.tenant_id, t.segment_key)}, version {t.version})")


def _out(t: MessageTemplate, sent: int = 0, feedback: dict | None = None) -> dict:
    return {"id": str(t.id), "version": t.version, "purpose": t.purpose, "channel": t.channel, "language": t.language,
            "segment_key": t.segment_key, "subject": t.subject, "body": t.body, "required_slots": t.required_slots,
            "status": t.status, "source": t.source, "created_by": t.created_by, "created_at": t.created_at.isoformat(),
            "reviewed_by": (t.reviewed_by or "").removeprefix(service.ADMIN) or None, "approved_by": service.approved_by(t) if t.status == "approved" else None, "reject_reason": t.reject_reason, "sent": sent,
            "feedback": feedback or {}, "wa_status": t.wa_status, "wa_reason": t.wa_reason, "wa_category": t.wa_category}


def _job(j: TemplateJob, kept: list[MessageTemplate] = ()) -> dict:
    return {"id": str(j.id), "prompt": j.prompt, "model": j.model, "status": j.status, "kept": j.kept, "dropped": j.dropped,
            "kept_drafts": [{"subject": t.subject, "body": t.body} for t in kept], "created_by": j.created_by,
            "created_at": j.created_at.isoformat()}


def _change(f, t: MessageTemplate, criteria_id: str | None) -> dict:
    """A message staff changed before approving it: our wording and theirs, both with places instead of the patient's details."""
    return {"id": str(f.id), "template": _out(t), "criteria_id": criteria_id, "reason": f.reason, "subject": f.subject, "body": f.body,
            "at": f.created_at.isoformat()}


def _criteria(c: TemplateCriteria, patients_: int) -> dict:
    return {"id": str(c.id), "name": c.name, "purpose": c.purpose, "segment_key": c.segment_key, "patients": patients_}


@router.get("")
def overview(p: Scope = Depends(scope), db: Session = Depends(get_db)):
    """The first screen: the criteria, what is missing, the messages that wait, and the choices for new criteria."""
    tenant = get_tenant(db, p.tenant_id)
    lang = tenant_lang(tenant)
    rows, people, own = service.list_criteria(db, tenant.id), service.patient_traits(db, tenant), service.own_names(db, tenant.id)
    messages, ids = service.message_counts(db, tenant.id, lang), {(c.purpose, c.segment_key): str(c.id) for c in rows}
    return {
        "clinic": {"id": str(tenant.id), "name": tenant.name},
        "changes": [_change(f, t, ids.get((t.purpose, t.segment_key))) for f, t in service.staff_changes(db, tenant.id, lang)],
        "criteria": [{**_criteria(c, service.patients_in(people, c.purpose, c.level, c.segment_key)),
                      "messages": messages.get((c.purpose, c.segment_key), [])} for c in rows],
        "proposals": service.proposals(people, {c.segment_key for c in rows if c.purpose == "reactivation"}),
        "in_review": [{**_out(t), "criteria_id": ids.get((t.purpose, t.segment_key))} for t in service.in_review(db, tenant.id, lang)],
        "whatsapp_stopped": [{**_out(t), "criteria_id": ids.get((t.purpose, t.segment_key))} for t in service.whatsapp_stopped(db, tenant.id, lang)],
        "waiting_cards": service.waiting_cards(db, tenant.id), "language": lang, "missing_links": service.missing_links(tenant),
        # The clinic's own services come first on the page; our general kinds are for messages that cover several of them.
        "treatments": [{"code": code, "category": i.category, "sensitive": i.sensitive} for code, i in segments.TREATMENTS.items()
                       if i.outreach and code != "other" and (not own.services or code in {s["code"] for s in own.services.values()})],
        "services": [{"id": k, "name": s["name"], "group": s["group"], "sensitive": segments.TREATMENTS[s["code"]].sensitive}
                     for k, s in own.services.items()],
        "groups": [{"id": k, "name": n} for k, n in own.groups.items()], "staff": [{"id": k, "name": n} for k, n in own.staff.items()],
        "names": own.names, "genders_known": patients.genders_known(db, tenant.id)}


@router.post("/criteria/preview")
def preview_criteria(body: Choices, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    """How many patients the choices match today, and whether these criteria exist already."""
    level, key = _do(service.check_criteria, own=service.own_names(db, p.tenant_id), **body.model_dump())
    found = service.find_criteria(db, p.tenant_id, body.purpose, key)
    return {"segment_key": key, "patients": service.patients_in(service.patient_traits(db, get_tenant(db, p.tenant_id)), body.purpose, level, key),
            "exists": str(found.id) if found else None}


@router.post("/criteria", status_code=201)
def create_criteria(body: CriteriaBody, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    c = _do(service.create_criteria, db, p.tenant_id, by=p.email, **body.model_dump())
    _log(db, p, f"created message criteria ({c.purpose}, {service.readable(db, p.tenant_id, c.segment_key)})")
    return {"id": str(c.id)}


@router.get("/criteria/{criteria_id}")
def open_criteria(criteria_id: uuid.UUID, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    own = service.own_names(db, p.tenant_id)
    c, tenant = _do(service.get_criteria, db, p.tenant_id, criteria_id), get_tenant(db, p.tenant_id)
    lang = tenant_lang(tenant)
    rows, jobs = service.messages_of(db, c, lang), service.jobs_of(db, c)
    sent, said = service.used_counts(db, [t.id for t in rows]), actions.feedback_counts(db, [t.id for t in rows])
    kept = service.kept_drafts(db, [j.id for j in jobs])
    return {"clinic": {"id": str(tenant.id), "name": tenant.name},
            **_criteria(c, service.patients_in(service.patient_traits(db, tenant), c.purpose, c.level, c.segment_key)),
            "messages": [_out(t, sent.get(t.id, 0), said.get(t.id)) for t in rows],
            "changes": [_change(f, t, str(c.id)) for f, t in service.staff_changes(db, tenant.id, lang, c)], "jobs": [_job(j, kept.get(j.id, ())) for j in jobs],
            "language": lang, "missing_links": service.missing_links(tenant), "example": service.example_values(c, tenant, own), "names": own.names,
            "ai_on": ai_agent.ai_on(patient_data=False), "ai_rules": ai_agent.TEMPLATE_SYSTEM, "max_versions": service.MAX_VERSIONS,
            "fallback": c.segment_key == segments.UNIVERSAL, "whatsapp": bool(tenant.whatsapp_from_number)}


@router.post("/criteria/{criteria_id}/rename")
def rename_criteria(criteria_id: uuid.UUID, body: NameBody, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    c = _do(service.rename_criteria, db, p.tenant_id, criteria_id, body.name)
    _log(db, p, f"renamed message criteria ({c.purpose}, {service.readable(db, p.tenant_id, c.segment_key)})")
    return {"name": c.name}


@router.post("/criteria/{criteria_id}/archive")
def archive_criteria(criteria_id: uuid.UUID, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    ids = _do(service.archive_criteria, db, p.tenant_id, criteria_id)
    c = db.get(TemplateCriteria, criteria_id)
    _log(db, p, f"archived message criteria ({c.purpose}, {service.readable(db, p.tenant_id, c.segment_key)})")
    _write_again(db, ids)
    return {"ok": True, "cards_written_again": len(ids)}


@router.post("/criteria/{criteria_id}/messages", status_code=201)
def write_message(criteria_id: uuid.UUID, body: CreateBody, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    c = _do(service.get_criteria, db, p.tenant_id, criteria_id)
    t = _do(service.create, db, p.tenant_id, purpose=c.purpose, channel=body.channel, language=tenant_lang(get_tenant(db, p.tenant_id)),
            level=c.level, key=c.segment_key, subject=body.subject, body=body.body, by=p.email)
    _log(db, p, f"wrote {_where(db, t)}")
    return _out(t)


@router.post("/criteria/{criteria_id}/generate")
def prepare_drafts(criteria_id: uuid.UUID, body: GenerateBody, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    """What the AI will be asked for these criteria: only the fixed choices, not even the name. Nothing is sent yet."""
    c = _do(service.get_criteria, db, p.tenant_id, criteria_id)
    return _job(_do(service.prepare_job, db, p.tenant_id, purpose=c.purpose, channel=body.channel,
                    language=tenant_lang(get_tenant(db, p.tenant_id)), level=c.level, key=c.segment_key, by=p.email,
                    booking_link=body.booking_link, count=body.count))


@router.post("/jobs/{job_id}/run")
def run_drafts(job_id: uuid.UUID, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    """Send the prepared request and check what comes back. Every draft is returned, kept or dropped with the reason."""
    job = _do(service.run_job, db, p.tenant_id, job_id)
    _log(db, p, f"asked the AI for message drafts ({job.prompt['purpose']}, {service.readable(db, p.tenant_id, job.segment_key)}): {job.kept} kept, {len(job.dropped)} dropped")
    return _job(job, service.kept_drafts(db, [job.id]).get(job.id, ()))


@router.post("/starters")
def starters(p: Scope = Depends(scope), db: Session = Depends(get_db)):
    n = service.add_starters(db, p.tenant_id, tenant_lang(get_tenant(db, p.tenant_id)), p.email)
    if n:
        _log(db, p, f"added {n} starter messages")
    return {"added": n}


@router.get("/treatments")
def treatment_messages(p: Scope = Depends(scope), db: Session = Depends(get_db)):
    """What "messages by treatment" would make, for the page to show before it starts."""
    return service.treatment_plan(db, p.tenant_id)


@router.post("/treatments")
def add_treatment_criteria(p: Scope = Depends(scope), db: Session = Depends(get_db)):
    """Make the criteria by kind of treatment. The page then asks for the drafts of one group at a time."""
    plan = service.treatment_plan(db, p.tenant_id, p.email)
    if plan["kinds"]:
        _log(db, p, f"set up message criteria for {len(plan['kinds'])} kinds of treatment")
    return plan


@router.post("/treatments/requests")
def prepare_treatment_set(body: GroupBody, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    """What one AI call will be asked for a group of treatments: only fixed choices. Nothing is sent yet."""
    return {"id": str(_do(service.prepare_set, db, p.tenant_id, body.group, p.email))}


@router.post("/treatments/requests/{batch_id}/run")
def run_treatment_set(batch_id: uuid.UUID, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    jobs = _do(service.run_set, db, p.tenant_id, batch_id)
    kept = sum(j.kept for j in jobs)
    _log(db, p, f"asked the AI for message drafts ({service.readable(db, p.tenant_id, jobs[0].segment_key)}): "
                f"{kept} kept, {sum(len(j.dropped) for j in jobs)} dropped")
    return {"kept": kept, "status": "failed" if all(j.status == "failed" for j in jobs) else "done"}


@router.post("/{template_id}/approve")
def approve(template_id: uuid.UUID, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    ids = _do(service.approve, db, p.tenant_id, template_id, service.ADMIN + p.email)
    _log(db, p, f"approved {_where(db, db.get(MessageTemplate, template_id))}")
    _write_again(db, ids)
    if db.get(MessageTemplate, template_id).channel == "whatsapp":  # saved first: a slow provider must not undo the approval
        return ask_meta(template_id, p, db)
    return {"ok": True, "cards_written_again": len(ids)}


@router.post("/{template_id}/whatsapp")
def ask_meta(template_id: uuid.UUID, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    """Send an approved WhatsApp message to Meta, or look whether Meta has answered."""
    t, ids = _do(service.register_whatsapp, db, p.tenant_id, template_id)
    _write_again(db, ids)
    return {"ok": True, "cards_written_again": len(ids), "wa_status": t.wa_status, "wa_reason": t.wa_reason,
            "wa_waits": t.wa_sid is None and t.wa_status is None}  # the clinic has no WhatsApp number yet


@router.post("/{template_id}/reject")
def reject(template_id: uuid.UUID, body: RejectBody, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    _do(service.reject, db, p.tenant_id, template_id, body.reason, p.email)
    _log(db, p, f"rejected {_where(db, db.get(MessageTemplate, template_id))}")
    return {"ok": True}


@router.post("/{template_id}/edit")
def edit(template_id: uuid.UUID, body: EditBody, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    t = _do(service.edit, db, p.tenant_id, template_id, subject=body.subject, body=body.body, by=p.email)
    _log(db, p, f"changed {_where(db, t)}")
    return _out(t)


@router.post("/{template_id}/retire")
def retire(template_id: uuid.UUID, p: Scope = Depends(scope), db: Session = Depends(get_db)):
    ids = _do(service.retire, db, p.tenant_id, template_id)
    _log(db, p, f"stopped using {_where(db, db.get(MessageTemplate, template_id))}")
    _write_again(db, ids)
    return {"ok": True, "cards_written_again": len(ids)}
