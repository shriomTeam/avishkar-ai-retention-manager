import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.modules import ai_agent, outreach, patients, reports
from app.modules.actions import service
from app.modules.actions.models import Action
from app.modules.tenancy import get_tenant, tenant_setting

router = APIRouter(tags=["actions"])

VIEWS = ("today", "awaiting", "sent", "done")


class ApproveBody(BaseModel):
    body: str | None = Field(None, max_length=1000)
    subject: str | None = Field(None, max_length=200)


class BulkBody(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=50)


class ChannelBody(BaseModel):
    channel: str = Field(pattern="^(sms|email|call)$")


class ChannelsBody(BaseModel):
    channels: list[str] = Field(min_length=1, max_length=3)


class BulkSendBody(BaseModel):
    channel: str = Field(pattern="^(sms|email|both)$")
    ids: list[uuid.UUID] | None = Field(default=None, max_length=200)  # None = everyone waiting


class CalledBody(BaseModel):
    outcome: str = "reached"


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


def _day_bounds(tz: ZoneInfo, now: datetime):
    local = now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    return local.astimezone(timezone.utc), (local + timedelta(days=1)).astimezone(timezone.utc)


def _card(a: Action, p) -> dict:
    is_call = a.channel in service.TASK_CHANNELS
    if is_call:
        label = "At check-in:" if a.channel == "in_person" else "Context:"
        preview = {"type": "context", "label": label, "text": a.draft_body or a.context}
    else:
        preview = {"type": "message", "text": a.draft_body or "Draft is being written..."}
    return {
        "id": str(a.id), "patient": {"id": str(a.patient_id), "name": p.full_name if p else "Patient"},
        "context": a.context, "variant": a.variant, "badge": {"label": a.badge_label, "type": a.badge_type},
        "action": a.action_text, "channel": a.channel, "status": a.status, "kind": a.kind,
        "preview": preview, "subject": a.draft_subject, "call_script": a.call_script,
        "primary_label": ("Flag at check-in" if a.channel == "in_person" else "Mark as called") if is_call else "Approve & send",
        "secondary_label": "Script" if is_call else "Edit",
        "ready": a.draft_body is not None, "ai_fallback": a.ai_fallback, "edited": a.edited,
        "block_reason": a.block_reason,
        # Text / Email / Call picker (tick any mix). in_person talking points stay as they are.
        "channels": service.channel_options(p) if a.channel in service.SWITCHABLE else [],
        "selected": service.selected_channels(a) if a.channel in service.SWITCHABLE else [a.channel],
        "previews": _previews(a),
    }


def _previews(a: Action) -> list[dict]:
    """The AI draft for each ticked channel, so staff see exactly what goes out."""
    out = []
    for ch in service.selected_channels(a) if a.channel in service.SWITCHABLE else []:
        d = (a.drafts or {}).get(ch) or {}
        if ch == a.channel:  # the main channel may hold staff edits
            d = {"body": a.draft_body, "subject": a.draft_subject, "summary": a.draft_body, "script": a.call_script}
        if ch == "sms":
            out.append({"channel": ch, "label": "Text", "text": d.get("body") or ""})
        elif ch == "email":
            out.append({"channel": ch, "label": "Email", "subject": d.get("subject"), "text": d.get("body") or ""})
        else:
            out.append({"channel": ch, "label": "Call", "text": d.get("summary") or a.context, "script": d.get("script")})
    return out


POSITIVE_KINDS = ("review_request", "membership_upsell")  # lower priority, but the digest must show them


def _digest(db: Session, awaiting_q, size: int) -> list[Action]:
    """Top cards by priority, but keep one slot for each positive kind (Growth, Upsell) so Today shows a mix."""
    reserved = []
    for kind in POSITIVE_KINDS:
        first = db.scalars(awaiting_q.where(Action.kind == kind).limit(1)).first()
        if first is not None and size - len(reserved) > 1:
            reserved.append(first)
    ids = {a.id for a in reserved}
    rest = [a for a in db.scalars(awaiting_q.limit(size)).all() if a.id not in ids][: size - len(reserved)]
    return sorted(rest + reserved, key=lambda a: (-a.priority, a.created_at))


@router.get("/today")
def today(view: str = "today", p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    if view not in VIEWS:
        raise HTTPException(400, "Unknown view")
    tenant = get_tenant(db, p.tenant_id)
    tz = ZoneInfo(tenant.timezone)
    now = datetime.now(timezone.utc)
    day_start, day_end = _day_bounds(tz, now)
    digest = int(tenant_setting(tenant, "today_digest_size"))

    base = select(Action).where(Action.tenant_id == p.tenant_id)
    awaiting_q = base.where(Action.status == "awaiting_approval").order_by(Action.priority.desc(), Action.created_at)
    awaiting_n = db.scalar(select(func.count()).select_from(awaiting_q.subquery())) or 0
    sent_n = db.scalar(select(func.count()).select_from(
        base.where(Action.status.in_(("approved", "sent"))).subquery())) or 0
    done_q = base.where(Action.status == "done", Action.completed_at >= day_start)
    done_n = db.scalar(select(func.count()).select_from(done_q.subquery())) or 0
    yesterday_n = db.scalar(select(func.count()).select_from(base.where(
        Action.status == "done", Action.completed_at >= day_start - timedelta(days=1),
        Action.completed_at < day_start).subquery())) or 0
    today_n = min(awaiting_n, digest)

    if view == "today":
        rows = _digest(db, awaiting_q, digest)
    elif view == "awaiting":
        rows = db.scalars(awaiting_q.limit(200)).all()
    elif view == "sent":
        rows = db.scalars(base.where(Action.status.in_(("approved", "sent"))).order_by(Action.sent_at.desc().nullslast()).limit(200)).all()
    else:
        rows = db.scalars(done_q.order_by(Action.completed_at.desc()).limit(200)).all()
    by_id = patients.get_patients(db, p.tenant_id, [a.patient_id for a in rows])

    week_rev, _ = reports.revenue_between(db, p.tenant_id, now - timedelta(days=7), now)
    day_rev, _ = reports.revenue_between(db, p.tenant_id, day_start, day_end)
    local_now = now.astimezone(tz)
    return {
        "heading": f"{today_n} patient{'s' if today_n != 1 else ''} need{'' if today_n != 1 else 's'} you today",
        "sub": f"{local_now:%A}, {local_now.day} {local_now:%B} · {awaiting_n} waiting for approval · "
               f"{yesterday_n} completed yesterday · ${week_rev:,.0f} recovered this week",
        "counts": {"today": today_n, "awaiting": awaiting_n, "sent": sent_n, "done": done_n},
        "cards": [_card(a, by_id.get(a.patient_id)) for a in rows],
        "footer": {"completed_today": done_n, "bookings_revenue": float(day_rev)},
        # Bulk Text / Email buttons: how many waiting patients each would reach.
        "bulk": {**service.bulk_preview(db, p.tenant_id), "email_problem": outreach.email_setup_problem(tenant)},
    }


def _set(db: Session, p: Principal, action_id: uuid.UUID, channels: list[str]) -> dict:
    try:
        a = service.set_channels(db, p.tenant_id, action_id, channels, p.email)
    except LookupError as exc:
        if str(exc) != "no draft":
            raise HTTPException(404, "Action not found") from None
        a = _handle(service.get_action_for_tenant, db, p.tenant_id, action_id)
        ai_agent.rewrite_action(db, a)  # older card without stored drafts: write all three now
        a = _handle(service.set_channels, db, p.tenant_id, action_id, channels, p.email)
    except service.ActionError as exc:
        raise HTTPException(409, str(exc)) from None
    return _card(a, patients.get_patient(db, p.tenant_id, a.patient_id))


@router.post("/actions/{action_id}/channels")
def change_channels(action_id: uuid.UUID, body: ChannelsBody, p: Principal = Depends(current_principal),
                    db: Session = Depends(get_db)):
    """Staff ticked any mix of Text, Email and Call. Instant: the AI already wrote each version."""
    return _set(db, p, action_id, body.channels)


@router.post("/actions/{action_id}/channel")
def change_channel(action_id: uuid.UUID, body: ChannelBody, p: Principal = Depends(current_principal),
                   db: Session = Depends(get_db)):
    """One channel only."""
    return _set(db, p, action_id, [body.channel])


@router.post("/actions/{action_id}/rewrite")
def rewrite(action_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """A fresh AI version of all three drafts. The card keeps its channel."""
    a = _handle(service.get_action_for_tenant, db, p.tenant_id, action_id)
    if a.status != "awaiting_approval":
        raise HTTPException(409, f"Action is {a.status}, not awaiting approval")
    result = ai_agent.rewrite_action(db, a)
    return {**_card(a, patients.get_patient(db, p.tenant_id, a.patient_id)), "rewrite": result}


@router.post("/actions/bulk-send")
def bulk_send(body: BulkSendBody, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Send everyone waiting (or the ticked cards) as text or as email. No consent, no send."""
    if body.channel == "email":
        problem = outreach.email_setup_problem(get_tenant(db, p.tenant_id))
        if problem:
            raise HTTPException(409, problem)
    result = _handle(service.bulk_send, db, p.tenant_id, body.channel, p.email, ids=body.ids,
                     write_draft=lambda a: ai_agent.rewrite_action(db, a))
    db.commit()  # approvals and outbox rows first; then hand off to the senders
    service.dispatch_outbox(db)
    return result


@router.post("/actions/{action_id}/approve")
def approve(action_id: uuid.UUID, body: ApproveBody | None = None, p: Principal = Depends(current_principal),
            db: Session = Depends(get_db)):
    body = body or ApproveBody()
    result = _handle(service.send_card, db, p.tenant_id, action_id, p.email, body.body, body.subject)
    db.commit()  # approvals and outbox rows are one transaction; then hand off
    service.dispatch_outbox(db)
    return {"ok": True, **result}


@router.post("/actions/approve-bulk")
def approve_bulk(body: BulkBody, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    ok, failed = 0, []
    for aid in body.ids:
        try:
            with db.begin_nested():
                service.send_card(db, p.tenant_id, aid, p.email)  # every channel ticked on the card
            ok += 1
        except (LookupError, service.ActionError) as exc:
            failed.append({"id": str(aid), "error": str(exc)})
    db.commit()
    service.dispatch_outbox(db)
    return {"approved": ok, "failed": failed}


@router.post("/actions/{action_id}/skip")
def skip(action_id: uuid.UUID, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    _handle(service.skip, db, p.tenant_id, action_id, p.email)
    return {"ok": True}


@router.post("/actions/{action_id}/called")
def called(action_id: uuid.UUID, body: CalledBody | None = None, p: Principal = Depends(current_principal),
           db: Session = Depends(get_db)):
    _handle(service.mark_called, db, p.tenant_id, action_id, p.email, (body or CalledBody()).outcome)
    return {"ok": True}


@router.post("/actions/manual", status_code=201)
def manual(body: ManualBody, p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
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
