"""Outreach execution: revalidate, send, record, and handle inbound replies and delivery status."""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules import actions, ai_agent, audit, patients
from app.modules.outreach import email_config
from app.modules.outreach.models import Message
from app.modules.outreach.providers import ProviderError, get_email_provider, get_sms_provider
from app.modules.tenancy import Tenant, get_tenant, get_tenant_by_sms_number, tenant_setting

log = logging.getLogger(__name__)

QUIET_START, QUIET_END = 9, 21  # TCPA: no texts before 8am or after 9pm local. We use a 9am to 9pm window.
SMS_FOOTER = " Reply STOP to opt out."


def _quiet_until(tenant: Tenant, now: datetime) -> datetime | None:
    """None when sending is allowed now. Otherwise the next 9am in the clinic's timezone."""
    local = now.astimezone(ZoneInfo(tenant.timezone))
    if QUIET_START <= local.hour < QUIET_END:
        return None
    nxt = local.replace(hour=QUIET_START, minute=0, second=0, microsecond=0)
    if local.hour >= QUIET_END:
        nxt += timedelta(days=1)
    return nxt.astimezone(timezone.utc)


def check_eligibility(db: Session, tenant: Tenant, patient, channel: str, now: datetime) -> str | None:
    """Return a block reason, or None when the message may go out."""
    if channel == "sms":
        if patient.sms_opted_out_at is not None or not patient.sms_opt_in:
            return "no_sms_consent"
        if not patient.phone:
            return "no_phone_number"
    elif channel == "email":
        if not patient.email_opt_in:
            return "no_email_consent"
        if email_config.live() and not email_config.email_settings(tenant)["postal_address"]:
            return "email_not_configured"  # CAN-SPAM: every marketing email needs the clinic's postal address
        if not patient.email:
            return "no_email_address"
    limit = int(tenant_setting(tenant, "max_messages_per_patient_per_7d"))
    recent = db.scalar(select(func.count()).select_from(Message).where(
        Message.patient_id == patient.id, Message.direction == "out", Message.status != "failed",
        Message.created_at >= now - timedelta(days=7))) or 0
    if recent >= limit:
        return "frequency_limit"
    return None


def send_action(db: Session, action_id: uuid.UUID, now: datetime | None = None) -> str:
    """Send one approved action. Safe to call twice. Returns a short result code.

    Commits twice on purpose: the 'queued' message row must be saved before the provider is called,
    so a retry after a crash cannot send the same action again.
    """
    now = now or datetime.now(timezone.utc)
    action = actions.get_action(db, action_id)
    if action is None:
        raise LookupError("action not found")
    if action.status != "approved":
        return "noop"  # already sent, blocked or cancelled: a duplicate task is harmless
    tenant = get_tenant(db, action.tenant_id)
    patient = patients.get_patient(db, action.tenant_id, action.patient_id)

    reason = check_eligibility(db, tenant, patient, action.channel, now)
    if reason:
        actions.mark_blocked(db, action, reason)
        return f"blocked:{reason}"
    if action.channel == "sms":
        later = _quiet_until(tenant, now)
        if later:
            actions.reschedule_send(db, action, later)
            audit.record(db, tenant.id, "rescheduled", f"{patient.full_name} - SMS held for quiet hours",
                         patient_id=patient.id, action_id=action.id)
            return "rescheduled"

    key = f"action-{action.id}-{action.channel}"
    msg = db.scalar(select(Message).where(Message.idempotency_key == key))
    if msg is not None and msg.status in ("sent", "delivered"):
        actions.mark_sent(db, action)
        return "noop"
    provider = get_sms_provider() if action.channel == "sms" else get_email_provider()
    body = action.draft_body or ""
    if action.channel == "sms":
        body += SMS_FOOTER
    else:
        es = email_config.email_settings(tenant)
        body += f"\n\n{es['from_name']}\n{es['postal_address'] or tenant.location}"
    if msg is None:
        msg = Message(tenant_id=tenant.id, patient_id=patient.id, action_id=action.id, channel=action.channel,
                      direction="out", body=body, subject=action.draft_subject, provider=provider.name,
                      status="queued", idempotency_key=key)
        db.add(msg)
    db.commit()  # save 'queued' before the call

    try:
        if action.channel == "sms":
            pid = provider.send(patient.phone, body, tenant.sms_from_number)
        else:
            pid = provider.send(patient.email, action.draft_subject or f"A note from {tenant.name}", body,
                                es["from_name"], es["from_email"])
    except ProviderError as exc:
        if not exc.permanent:
            raise  # queue retries
        msg.status, msg.error = "failed", str(exc)[:200]
        actions.mark_failed(db, action, str(exc))
        return "failed"

    msg.status, msg.provider_message_id, msg.updated_at = "sent", pid, now
    actions.mark_sent(db, action)
    audit.record(db, tenant.id, "message_sent", f"{patient.full_name} - {action.channel.upper()} sent",
                 status="sent", actor_type="system", patient_id=patient.id, action_id=action.id,
                 meta={"provider": provider.name})
    return "sent"


# ---------- inbound ----------

def record_inbound_sms(db: Session, to_number: str, from_number: str, body: str, provider_message_id: str) -> str:
    tenant = get_tenant_by_sms_number(db, to_number)
    if tenant is None:
        return "unknown_number"
    if db.scalar(select(Message.id).where(Message.provider_message_id == provider_message_id)):
        return "duplicate"
    patient = patients.find_patient_by_phone(db, tenant.id, from_number)
    if patient is None:
        return "unknown_patient"
    return _handle_reply(db, tenant, patient, "sms", body, provider_message_id)


def _handle_reply(db: Session, tenant: Tenant, patient, channel: str, body: str, provider_message_id: str) -> str:
    db.add(Message(tenant_id=tenant.id, patient_id=patient.id, channel=channel, direction="in", body=body[:2000],
                   provider="twilio" if channel == "sms" else "sendgrid", provider_message_id=provider_message_id,
                   status="received"))
    analysis = ai_agent.classify_reply(body)
    new_action_id = None

    if analysis.intent == "opt_out":
        patients.mark_sms_opted_out(db, patient.id)
        audit.record(db, tenant.id, "reply_received", f"{patient.full_name} - opted out of SMS", status="replied",
                     actor_type="patient", patient_id=patient.id)
        return "opted_out"

    actions.mark_replied(db, tenant.id, patient.id)
    audit.record(db, tenant.id, "reply_received", f"{patient.full_name} - reply received ({analysis.intent.replace('_', ' ')})",
                 status="replied", actor_type="patient", patient_id=patient.id, meta={"sentiment": analysis.sentiment})

    if analysis.intent in ("booking_request", "question", "complaint"):
        complaint = analysis.intent == "complaint"
        a = actions.create_action(
            db, patient, "reply_followup", source="reply", priority=95 if complaint else 85, channel="call",
            badge_type="recovery" if complaint else ("critical" if analysis.intent == "booking_request" else "high"),
            badge_label="Recovery" if complaint else ("Critical" if analysis.intent == "booking_request" else "High"),
            variant="recovery" if complaint else "standard", context=analysis.summary)
        if a:
            actions.apply_draft(
                db, a, action_text="Call or text the patient back today" if not complaint else "Personal call to resolve the concern",
                body=analysis.summary, subject=None,
                call_script="Read the patient's reply first. Thank them, answer the question or concern, and offer a time to book.",
                sentiment=analysis.sentiment, channel="call", model="reply-classifier", fallback=False)
            audit.record(db, tenant.id, "escalation", f"{patient.full_name} - reply needs a human ({analysis.intent.replace('_', ' ')})",
                         status="escalated", patient_id=patient.id, action_id=a.id)
            new_action_id = a.id
    return "escalated" if new_action_id else "recorded"


def update_delivery(db: Session, provider_message_id: str, status: str, error: str | None = None) -> bool:
    """Delivery receipts from Twilio and SendGrid. Never moves a message backwards."""
    pid = provider_message_id.split(".")[0]
    msg = db.scalar(select(Message).where(Message.provider_message_id == pid, Message.direction == "out"))
    if msg is None:
        return False
    rank = {"queued": 0, "sent": 1, "delivered": 2, "failed": 3}
    if rank.get(status, 0) <= rank.get(msg.status, 0) and status != "failed":
        return True
    msg.status, msg.error, msg.updated_at = status, (error or None), datetime.now(timezone.utc)
    if status == "failed":
        audit.record(db, msg.tenant_id, "delivery_failed", "Message could not be delivered", status="escalated",
                     patient_id=msg.patient_id, action_id=msg.action_id, meta={"error": (error or "")[:100]})
    return True


def record_email_unsubscribe(db: Session, provider_message_id: str) -> None:
    msg = db.scalar(select(Message).where(Message.provider_message_id == provider_message_id.split(".")[0]))
    if msg:
        patients.mark_email_opted_out(db, msg.patient_id)
        audit.record(db, msg.tenant_id, "reply_received", "Patient unsubscribed from email", status="replied",
                     actor_type="patient", patient_id=msg.patient_id)


def send_test_email(tenant: Tenant, to: str) -> str:
    """Send one sample email with the clinic's sender settings. Returns the provider name."""
    es = email_config.email_settings(tenant)
    provider = get_email_provider()
    body = (f"This is a test email from Avishkar.\n\nIf you can read this, the sender settings for {tenant.name} work."
            f"\n\n{es['from_name']}\n{es['postal_address'] or tenant.location}")
    provider.send(to, "Test email from Avishkar", body, es["from_name"], es["from_email"])
    return provider.name


def send_test_sms(tenant: Tenant, to: str) -> str:
    """Send one sample text from the clinic's sending number. Returns the provider name."""
    if not tenant.sms_from_number:
        raise ProviderError("This clinic has no sending number yet", permanent=True)
    provider = get_sms_provider()
    provider.send(to, f"Test message from {tenant.name}, sent with Avishkar. If you can read this, SMS sending works.", tenant.sms_from_number)
    return provider.name
