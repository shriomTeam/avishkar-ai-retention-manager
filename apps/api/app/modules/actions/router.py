import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.message_rules import MedicineNamed
from app.core.security import Principal, require
from app.modules import outreach, patients, reports, rules, templates
from app.modules.actions import service
from app.modules.actions.models import Action
from app.modules.tenancy import get_tenant, money_text, tenant_setting

router = APIRouter(tags=["actions"])

NO_MESSAGE_YET = "No approved message fits this patient yet. Write your own, or call them."
VIEWS = ("today", "contacted", "booked", "skipped")


class ApproveBody(BaseModel):
    body: str | None = Field(None, max_length=service.EMAIL_LIMIT)  # a text is shorter: see service.approve
    subject: str | None = Field(None, max_length=200)
    why: Literal["tone", "length", "wrong", "personal", "other"] | None = None  # why staff changed the text, for Avishkar
    share: bool = False  # staff let Avishkar read the new text
    confirm_medicine: bool = False


class BulkBody(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=50)


class ChannelBody(BaseModel):
    channel: str = Field(pattern="^(sms|email|whatsapp|call)$")


class ChannelsBody(BaseModel):
    channels: list[str] = Field(min_length=1, max_length=4)


class BulkSendBody(BaseModel):
    channel: str = Field(pattern="^(sms|email|whatsapp|both)$")
    ids: list[uuid.UUID] | None = Field(default=None, max_length=200)  # None = everyone waiting


class CalledBody(BaseModel):
    outcome: str = "reached"
    note: str = Field("", max_length=500)


class SkipBody(BaseModel):
    reason: str | None = Field(default=None, max_length=24)  # wrong_number | not_interested | other


class ManualBody(BaseModel):
    patient_id: uuid.UUID
    kind: str = "reactivation"


def _handle(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except LookupError:
        raise HTTPException(404, "Action not found") from None
    except service.ActionError as exc:
        raise HTTPException(409, str(exc)) from None
    except MedicineNamed as exc:
        raise HTTPException(428, str(exc)) from None  # 428: the screen asks "Send anyway?"


def _day_bounds(tz: ZoneInfo, now: datetime):
    local = now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    return local.astimezone(timezone.utc), (local + timedelta(days=1)).astimezone(timezone.utc)


def _card(a: Action, p, tenant) -> dict:
    is_call = a.channel in service.TASK_CHANNELS
    if is_call:
        label = "At check-in:" if a.channel == "in_person" else "Context:"
        preview = {"type": "context", "label": label, "text": a.draft_body or a.context}
    else:
        waiting = "Preparing the message..." if a.status == "pending_ai" else NO_MESSAGE_YET
        preview = {"type": "message", "text": a.draft_body or waiting}
    return {
        "id": str(a.id), "patient": {"id": str(a.patient_id), "name": p.full_name if p else "Patient"},
        "context": a.context, "variant": a.variant, "badge": {"label": a.badge_label, "type": a.badge_type},
        "action": a.action_text, "channel": a.channel, "status": a.status, "kind": a.kind,
        "preview": preview, "subject": a.draft_subject, "call_script": a.call_script,
        "primary_label": ("Flag at check-in" if a.channel == "in_person" else "Mark as called") if is_call else "Approve & send",
        "secondary_label": "Script" if is_call else "Edit",
        "ready": a.draft_body is not None, "ai_fallback": a.ai_fallback, "edited": a.edited, "takes_feedback": service.takes_feedback(a),
        "block_reason": a.block_reason,
        # The Today score and why this patient is on the list.
        "score": a.score, "reason": a.reason, "attempts": a.attempts or 0,
        "attempted_at": a.attempted_at.isoformat() if a.attempted_at else None,
        "contacted_at": (a.sent_at or a.approved_at or a.completed_at).isoformat() if (a.sent_at or a.approved_at or a.completed_at) else None,
        "booked_at": a.booked_at.isoformat() if a.booked_at else None,
        "skip_reason": a.skip_reason, "call_outcome": a.call_outcome,
        # Text / Email / Call picker (tick any mix). in_person talking points stay as they are.
        "channels": service.channel_options(p, tenant) if a.channel in service.SWITCHABLE else [],
        "selected": service.selected_channels(a) if a.channel in service.SWITCHABLE else [a.channel],
        "previews": _previews(a),
    }


def _previews(a: Action) -> list[dict]:
    """The finished message for each ticked channel, so staff see exactly what goes out."""
    out = []
    for ch in service.selected_channels(a) if a.channel in service.SWITCHABLE else []:
        d = (a.drafts or {}).get(ch) or {}
        if ch == a.channel:  # the main channel may hold staff edits
            d = {"body": a.draft_body, "subject": a.draft_subject, "summary": a.draft_body, "script": a.call_script}
        if ch in ("sms", "whatsapp"):
            out.append({"channel": ch, "label": "Text" if ch == "sms" else "WhatsApp", "text": d.get("body") or "", "made": service.how_made(a, ch)})
        elif ch == "email":
            out.append({"channel": ch, "label": "Email", "subject": d.get("subject"), "text": d.get("body") or "",
                        "made": service.how_made(a, ch)})
        else:
            out.append({"channel": ch, "label": "Call", "text": d.get("summary") or a.context, "script": d.get("script"),
                        "made": service.how_made(a, ch)})
    return out


def _today_rows(db: Session, tenant_id: uuid.UUID, size: int, dormant_days: int, now: datetime) -> list[Action]:
    """The Today list: cards that need staff (replies, manual ones) first, then the scored patients highest first.
    Growth and Upsell keep a reserved place each, and those places count toward the list size. Nurture cards are not
    here (service.NURTURE_KINDS): they follow a client's cycle, not the dormant rule, and are approved on the
    Nurture page.

    A scored patient is on the list only once they are dormant: their last visit is at least the clinic's
    "Dormant after (days)" ago. The setting applies the moment it is saved, before the rules run again."""
    base = select(Action).where(Action.tenant_id == tenant_id, Action.kind.not_in(service.NURTURE_KINDS))
    pinned = db.scalars(base.where(
        Action.status.in_(("pending_ai", "awaiting_approval")), Action.kind != "outreach",
        ~((Action.kind.in_(service.POSITIVE_KINDS)) & (Action.source == "rules"))).order_by(Action.priority.desc(), Action.created_at)).all()
    reserved = []
    for kind in service.POSITIVE_KINDS:
        first = db.scalars(base.where(Action.status.in_(("pending_ai", "awaiting_approval")), Action.kind == kind,
                                      Action.source == "rules")
                           .order_by(Action.priority.desc(), Action.created_at).limit(1)).first()
        if first is not None and size - len(reserved) > 1:
            reserved.append(first)
    seen_recently = select(patients.Patient.id).where(
        patients.Patient.tenant_id == tenant_id, patients.Patient.last_visit_at.is_not(None),
        patients.Patient.last_visit_at > now - timedelta(days=dormant_days))
    scored = db.scalars(base.where(Action.kind == "outreach", Action.status.in_(("pending_ai", "awaiting_approval")),
                                   Action.patient_id.not_in(seen_recently))
                        .order_by(Action.priority.desc(), Action.created_at).limit(size - len(reserved))).all()
    return list(pinned) + sorted(list(scored) + reserved, key=lambda a: (-a.priority, a.created_at))


def _history_q(tenant_id: uuid.UUID, view: str):
    when = func.coalesce(Action.sent_at, Action.approved_at, Action.completed_at)
    q = select(Action).where(Action.tenant_id == tenant_id, Action.kind.in_(service.OUTREACH_KINDS))
    if view == "contacted":
        q = q.where(Action.status.in_(("approved", "sent", "done")), Action.booked_at.is_(None))
    elif view == "booked":
        q = q.where(Action.booked_at.is_not(None))
    else:
        q = q.where(Action.status == "skipped", Action.skip_reason.is_not(None), Action.restored_at.is_(None))
    return q, when


def _one_per_patient(rows) -> list[Action]:
    seen, out = set(), []
    for a in rows:
        if a.patient_id not in seen:
            seen.add(a.patient_id)
            out.append(a)
    return out


@router.get("/today")
def today(view: str = "today", p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    if view not in VIEWS:
        raise HTTPException(400, "Unknown view")
    tenant = get_tenant(db, p.tenant_id)
    tz = ZoneInfo(tenant.timezone)
    now = datetime.now(timezone.utc)
    day_start, day_end = _day_bounds(tz, now)
    size = int(tenant_setting(tenant, "today_digest_size"))

    # First time this clinic opens Today on a new day: fill the list now, without waiting for the daily job.
    state = db.get(service.TodayState, p.tenant_id)
    if state is None or state.day != now.astimezone(tz).date():
        new_ids = rules.run_rules(db, tenant, now)
        db.commit()
        service.request_analysis(new_ids)

    base = select(Action).where(Action.tenant_id == p.tenant_id, Action.kind.not_in(service.NURTURE_KINDS))
    today_rows = _today_rows(db, p.tenant_id, size, int(tenant_setting(tenant, "dormant_days")), now)
    counts = {"today": len(today_rows)}
    for v in ("contacted", "booked", "skipped"):
        q, _ = _history_q(p.tenant_id, v)
        counts[v] = db.scalar(select(func.count()).select_from(q.with_only_columns(Action.patient_id).distinct().subquery())) or 0
    done_n = db.scalar(select(func.count()).select_from(
        base.where(Action.status == "done", Action.completed_at >= day_start).subquery())) or 0
    yesterday_n = db.scalar(select(func.count()).select_from(base.where(
        Action.status == "done", Action.completed_at >= day_start - timedelta(days=1),
        Action.completed_at < day_start).subquery())) or 0

    if view == "today":
        rows = today_rows
    else:
        q, when = _history_q(p.tenant_id, view)
        rows = _one_per_patient(db.scalars(q.order_by(when.desc().nullslast()).limit(400)).all())[:200]
    by_id = patients.get_patients(db, p.tenant_id, [a.patient_id for a in rows])

    week_rev, _ = reports.revenue_between(db, p.tenant_id, now - timedelta(days=7), now)
    local_now = now.astimezone(tz)
    n = counts["today"]
    ids = [a.id for a in today_rows if a.status == "awaiting_approval"]
    return {
        "heading": f"{n} patient{'s' if n != 1 else ''} need{'' if n != 1 else 's'} you today",
        "sub": f"{local_now:%A}, {local_now.day} {local_now:%B} · {counts['contacted']} contacted · "
               f"{yesterday_n} completed yesterday · {money_text(tenant, week_rev)} recovered this week",
        "counts": counts,
        "cards": [_card(a, by_id.get(a.patient_id), tenant) for a in rows],
        "footer": {"completed_today": done_n, "bookings_revenue": float(reports.revenue_between(db, p.tenant_id, day_start, day_end)[0])},
        # Bulk Text / Email buttons: how many of the cards on the list each would reach.
        "bulk": {**service.bulk_preview(db, p.tenant_id, ids), "ids": [str(i) for i in ids],
                 "email_problem": outreach.email_setup_problem(tenant)},
    }


def _set(db: Session, p: Principal, action_id: uuid.UUID, channels: list[str]) -> dict:
    try:
        a = service.set_channels(db, p.tenant_id, action_id, channels, p.email)
    except LookupError as exc:
        if str(exc) != "no draft":
            raise HTTPException(404, "Action not found") from None
        a = _handle(service.get_action_for_tenant, db, p.tenant_id, action_id)
        templates.fill_missing(db, a)  # an older card, or a channel that had no template then: look again now
        try:
            a = service.set_channels(db, p.tenant_id, action_id, channels, p.email)
        except LookupError:
            raise HTTPException(409, "No approved message for this channel yet") from None
        except service.ActionError as again:
            raise HTTPException(409, str(again)) from None
    except service.ActionError as exc:
        raise HTTPException(409, str(exc)) from None
    return _card(a, patients.get_patient(db, p.tenant_id, a.patient_id), get_tenant(db, p.tenant_id))


@router.post("/actions/{action_id}/channels")
def change_channels(action_id: uuid.UUID, body: ChannelsBody, p: Principal = Depends(require(perm.MESSAGES_SEND)),
                    db: Session = Depends(get_db)):
    """Staff ticked any mix of Text, Email, WhatsApp and Call. Instant: each version is already on the card."""
    return _set(db, p, action_id, body.channels)


@router.post("/actions/{action_id}/channel")
def change_channel(action_id: uuid.UUID, body: ChannelBody, p: Principal = Depends(require(perm.MESSAGES_SEND)),
                   db: Session = Depends(get_db)):
    """One channel only."""
    return _set(db, p, action_id, [body.channel])


@router.post("/actions/{action_id}/rewrite")
def rewrite(action_id: uuid.UUID, p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    """Another approved message for this patient, on every channel. No AI: the next one that fits is picked."""
    a = _handle(service.get_action_for_tenant, db, p.tenant_id, action_id)
    if a.status != "awaiting_approval":
        raise HTTPException(409, f"Action is {a.status}, not awaiting approval")
    result = templates.another_version(db, a)
    return {**_card(a, patients.get_patient(db, p.tenant_id, a.patient_id), get_tenant(db, p.tenant_id)), "rewrite": result}


@router.post("/actions/bulk-send")
def bulk_send(body: BulkSendBody, p: Principal = Depends(require(perm.MESSAGES_BULK_SEND)), db: Session = Depends(get_db)):
    """Send everyone waiting (or the ticked cards) as text or as email. No consent, no send."""
    if body.channel == "email":
        problem = outreach.email_setup_problem(get_tenant(db, p.tenant_id))
        if problem:
            raise HTTPException(409, problem)
    result = _handle(service.bulk_send, db, p.tenant_id, body.channel, p.email, ids=body.ids,
                     write_draft=lambda a: templates.fill_missing(db, a))
    db.commit()  # approvals and outbox rows first; then hand off to the senders
    service.dispatch_outbox(db)
    return result


@router.post("/actions/{action_id}/approve")
def approve(action_id: uuid.UUID, body: ApproveBody | None = None, p: Principal = Depends(require(perm.MESSAGES_SEND)),
            db: Session = Depends(get_db)):
    body = body or ApproveBody()
    result = _handle(service.send_card, db, p.tenant_id, action_id, p.email, body.body, body.subject, body.why, body.share,
                     body.confirm_medicine)
    db.commit()  # approvals and outbox rows are one transaction; then hand off
    service.dispatch_outbox(db)
    return {"ok": True, **result}


@router.post("/actions/approve-bulk")
def approve_bulk(body: BulkBody, p: Principal = Depends(require(perm.MESSAGES_BULK_SEND)), db: Session = Depends(get_db)):
    ok, failed = 0, []
    for aid in body.ids:
        try:
            with db.begin_nested():
                service.send_card(db, p.tenant_id, aid, p.email)  # every channel ticked on the card
            ok += 1
        except (LookupError, service.ActionError, MedicineNamed) as exc:
            failed.append({"id": str(aid), "error": str(exc)})
    db.commit()
    service.dispatch_outbox(db)
    return {"approved": ok, "failed": failed}


@router.post("/actions/{action_id}/skip")
def skip(action_id: uuid.UUID, body: SkipBody | None = None, p: Principal = Depends(require(perm.MESSAGES_SEND)),
         db: Session = Depends(get_db)):
    _handle(service.skip, db, p.tenant_id, action_id, p.email, (body or SkipBody()).reason)
    return {"ok": True}


@router.post("/actions/{action_id}/restore")
def restore(action_id: uuid.UUID, p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    """Take a patient off the Skipped list. They can be chosen for Today again."""
    _handle(service.restore, db, p.tenant_id, action_id, p.email)
    return {"ok": True}


@router.post("/actions/{action_id}/called")
def called(action_id: uuid.UUID, body: CalledBody | None = None, p: Principal = Depends(require(perm.MESSAGES_SEND)),
           db: Session = Depends(get_db)):
    body = body or CalledBody()
    _handle(service.mark_called, db, p.tenant_id, action_id, p.email, body.outcome, body.note)
    return {"ok": True}


@router.post("/actions/manual", status_code=201)
def manual(body: ManualBody, p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    """'Add to Today' and 'Start outreach' buttons."""
    if body.kind not in service.KIND_LABELS:
        raise HTTPException(400, "Unknown action kind")
    patient = patients.get_patient(db, p.tenant_id, body.patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found")
    a = service.create_action(
        db, patient, body.kind, source="manual", priority=100, badge_type=patient.risk_level or "high",
        badge_label=(patient.risk_level or "high").title(),
        context=f"{patient.main_treatment or 'Visit'} · added by {p.email}")
    if a is None:
        raise HTTPException(409, "This patient already has an open action of this kind")
    db.commit()
    service.request_analysis([a.id])
    return {"id": str(a.id)}
