import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tasks import enqueue
from app.modules import audit
from app.modules.actions.models import OPEN_STATUSES, Action, Outbox
from app.modules.patients import Patient

log = logging.getLogger(__name__)

KIND_LABELS = {
    "reactivation": "Reactivation", "recall": "Treatment recall",
    "package_expiry": "Package expiring", "service_recovery": "Service recovery",
    "reply_followup": "Follow up on reply", "reply": "Reply to patient",
    "review_request": "Review request", "membership_upsell": "Membership pitch",
}

# Tasks for a person, not messages: a phone call, or a talking point at the next visit.
TASK_CHANNELS = ("call", "in_person")


def urgency(priority: int) -> tuple[str, str]:
    """The badge on a card: how urgent is this patient? (type, label)"""
    if priority >= 80:
        return "critical", "Critical"
    if priority >= 60:
        return "high", "High"
    return "watch", "Watch"


class ActionError(Exception):
    """Raised for rule violations the API turns into 4xx answers."""


# ---------- creation ----------

def choose_channel(p: Patient) -> str:
    if p.sms_opt_in and p.phone:
        return "sms"
    if p.email_opt_in and p.email:
        return "email"
    return "call"


def create_action(db: Session, patient: Patient, kind: str, *, source: str = "rules", priority: int = 0,
                  badge_type: str | None = None, badge_label: str | None = None, context: str = "",
                  variant: str = "standard", channel: str | None = None, cooldown_days: int | None = None) -> Action | None:
    """Create one action. Returns None when an open or recent action of the same kind already exists."""
    cooldown = get_settings().action_cooldown_days if cooldown_days is None else cooldown_days
    if source == "rules":
        recent = db.scalar(select(func.count()).select_from(Action).where(
            Action.patient_id == patient.id, Action.kind == kind,
            Action.created_at >= datetime.now(timezone.utc) - timedelta(days=cooldown)))
        if recent:
            return None
    if badge_type is None or badge_label is None:
        badge_type, badge_label = urgency(priority)
    a = Action(tenant_id=patient.tenant_id, patient_id=patient.id, kind=kind, source=source, variant=variant,
               badge_type=badge_type, badge_label=badge_label, channel=channel or choose_channel(patient),
               priority=priority, context=context, action_text=KIND_LABELS.get(kind, kind))
    try:
        with db.begin_nested():
            db.add(a)
            db.flush()
    except IntegrityError:
        return None  # an open action of this kind already exists
    audit.record(db, patient.tenant_id, "action_created", f"{patient.full_name} - {KIND_LABELS.get(kind, kind)} suggested",
                 patient_id=patient.id, action_id=a.id, meta={"source": source})
    return a


def request_analysis(action_ids: list[uuid.UUID]) -> None:
    """Ask the AI worker to draft each action. Call after the transaction has committed."""
    for aid in action_ids:
        enqueue(get_settings().queue_ai, "/internal/ai/analyze", {"action_id": str(aid)}, task_id=f"ai-{aid}")


def apply_draft(db: Session, action: Action, *, action_text: str, body: str | None, subject: str | None,
                call_script: str | None, sentiment: str | None, channel: str | None, model: str, fallback: bool) -> None:
    action.action_text = action_text
    action.draft_body, action.draft_subject, action.call_script = body, subject, call_script
    action.sentiment, action.ai_model, action.ai_fallback = sentiment, model, fallback
    if channel in ("sms", "email", "call"):
        action.channel = channel
    action.status = "awaiting_approval"
    audit.record(db, action.tenant_id, "ai_draft", "AI draft ready for review", patient_id=action.patient_id,
                 action_id=action.id, meta={"model": model, "fallback": fallback})


# ---------- human decisions ----------

def _load(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, lock: bool = False) -> Action:
    stmt = select(Action).where(Action.id == action_id, Action.tenant_id == tenant_id)
    a = db.scalar(stmt.with_for_update() if lock else stmt)
    if a is None:
        raise LookupError("action not found")
    return a


def approve(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, user_email: str,
            body: str | None = None, subject: str | None = None) -> Action:
    """Approve, optionally with edits. Writes the outbox row in the same transaction."""
    a = _load(db, tenant_id, action_id, lock=True)
    if a.status != "awaiting_approval":
        raise ActionError(f"Action is {a.status}, not awaiting approval")
    if a.channel in TASK_CHANNELS:
        raise ActionError("This task is completed with 'mark as done', not sent")
    patient = db.get(Patient, a.patient_id)
    if body is not None and body.strip() != (a.draft_body or "").strip():
        if not body.strip() or len(body) > 1000:
            raise ActionError("Message must be 1 to 1000 characters")
        a.draft_body, a.edited = body.strip(), True
        audit.record(db, tenant_id, "edit", f"{patient.full_name} - message edited before sending",
                     actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=a.id)
    if subject is not None and a.channel == "email":
        a.draft_subject = subject.strip()[:200]
    if not a.draft_body:
        raise ActionError("There is no message to send")
    a.status, a.approved_by, a.approved_at = "approved", user_email, datetime.now(timezone.utc)
    db.add(Outbox(tenant_id=tenant_id, action_id=a.id, kind="send"))
    audit.record(db, tenant_id, "approval", f"{patient.full_name} - {a.channel.upper()} approved",
                 status="sent", actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=a.id)
    db.flush()
    return a


def skip(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, user_email: str) -> Action:
    a = _load(db, tenant_id, action_id, lock=True)
    if a.status != "awaiting_approval":
        raise ActionError(f"Action is {a.status}, not awaiting approval")
    a.status, a.skipped_by, a.completed_at = "skipped", user_email, datetime.now(timezone.utc)
    audit.record(db, tenant_id, "skip", f"{_name(db, a)} - action skipped", actor_type="user", actor_id=user_email,
                 patient_id=a.patient_id, action_id=a.id)
    return a


CALL_OUTCOMES = {"reached", "no_answer", "left_voicemail", "booked", "declined", "flagged"}


def mark_called(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, user_email: str, outcome: str = "reached") -> Action:
    if outcome not in CALL_OUTCOMES:
        raise ActionError("Unknown call outcome")
    a = _load(db, tenant_id, action_id, lock=True)
    if a.channel not in TASK_CHANNELS or a.status != "awaiting_approval":
        raise ActionError("This is not an open task")
    a.status, a.call_outcome, a.completed_at = "done", outcome, datetime.now(timezone.utc)
    a.sent_at = a.completed_at
    what = "flagged for the next visit" if a.channel == "in_person" else f"call completed ({outcome.replace('_', ' ')})"
    audit.record(db, tenant_id, "call_done", f"{_name(db, a)} - {what}",
                 status="sent", actor_type="user", actor_id=user_email, patient_id=a.patient_id, action_id=a.id)
    return a


def _name(db: Session, a: Action) -> str:
    p = db.get(Patient, a.patient_id)
    return p.full_name if p else "Patient"


# ---------- outbox dispatcher ----------

def dispatch_outbox(db: Session, limit: int = 50) -> int:
    """Submit pending outbox rows to the outreach queue. Safe to run in parallel (SKIP LOCKED)."""
    rows = db.scalars(select(Outbox).where(Outbox.status == "pending").order_by(Outbox.created_at)
                      .limit(limit).with_for_update(skip_locked=True)).all()
    done = 0
    for row in rows:
        try:
            enqueue(get_settings().queue_outreach, "/internal/outreach/send", {"action_id": str(row.action_id)},
                    task_id=f"send-{row.action_id}-{row.attempts}", run_at=row.run_at)
            row.status, row.dispatched_at = "dispatched", datetime.now(timezone.utc)
            done += 1
        except Exception as exc:  # leave pending; the next tick retries
            row.attempts += 1
            row.last_error = str(exc)[:500]
            log.exception("outbox dispatch failed for %s", row.id)
    db.flush()
    return done


def reschedule_send(db: Session, action: Action, run_at: datetime) -> None:
    """Quiet hours: put the send back on the outbox for later."""
    row = db.scalar(select(Outbox).where(Outbox.action_id == action.id, Outbox.kind == "send"))
    if row:
        row.status, row.run_at = "pending", run_at
        row.attempts += 1  # new Cloud Tasks name: finished task names cannot be reused


# ---------- state changes used by outreach and webhooks ----------

def get_action(db: Session, action_id: uuid.UUID) -> Action | None:
    return db.get(Action, action_id)


def mark_sent(db: Session, action: Action) -> None:
    action.status, action.sent_at = "sent", datetime.now(timezone.utc)


def mark_blocked(db: Session, action: Action, reason: str) -> None:
    action.status, action.block_reason, action.completed_at = "blocked", reason, datetime.now(timezone.utc)
    audit.record(db, action.tenant_id, "blocked", f"{_name(db, action)} - not sent ({reason.replace('_', ' ')})",
                 status="escalated", patient_id=action.patient_id, action_id=action.id, meta={"reason": reason})


def mark_failed(db: Session, action: Action, reason: str) -> None:
    action.status, action.block_reason, action.completed_at = "failed", reason[:64], datetime.now(timezone.utc)
    audit.record(db, action.tenant_id, "send_failed", f"{_name(db, action)} - send failed", status="escalated",
                 patient_id=action.patient_id, action_id=action.id, meta={"reason": reason[:200]})


def mark_replied(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> None:
    """A patient answered. Move the latest sent action to done."""
    a = db.scalar(select(Action).where(Action.tenant_id == tenant_id, Action.patient_id == patient_id,
                                       Action.status == "sent").order_by(Action.sent_at.desc()).limit(1))
    if a:
        a.status, a.replied_at, a.completed_at = "done", datetime.now(timezone.utc), datetime.now(timezone.utc)


def count_in_outreach(db: Session, tenant_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(Action).where(
        Action.tenant_id == tenant_id, Action.status.in_(OPEN_STATUSES))) or 0


def patients_in_outreach(db: Session, tenant_id: uuid.UUID) -> set[uuid.UUID]:
    return set(db.scalars(select(Action.patient_id).where(
        Action.tenant_id == tenant_id, Action.status.in_(OPEN_STATUSES))))
