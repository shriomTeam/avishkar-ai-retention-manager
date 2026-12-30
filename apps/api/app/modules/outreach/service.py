"""Outreach execution: revalidate, send, record, and handle inbound replies and delivery status."""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.events import emit, reported
from app.core.holidays_fr import is_holiday
from app.core.message_rules import MedicineNamed, medicine_named
from app.core.tasks import enqueue
from app.modules import actions, ai_agent, audit, brand, patients, templates, whatsapp
from app.modules.outreach import email_config, unsubscribe
from app.modules.outreach.models import Message
from app.modules.outreach.providers import ProviderError, get_email_provider, get_sms_provider
from app.modules.tenancy import (
    Tenant,
    demo_mode,
    get_tenant,
    get_tenant_by_sms_number,
    is_sender_name,
    quiet_hours_off,
    sending_paused,
    tenant_lang,
    tenant_setting,
)

log = logging.getLogger(__name__)

QUIET_START, QUIET_END = 9, 21  # TCPA: no texts before 8am or after 9pm local. We use a 9am to 9pm window.
SMS_FOOTERS = {"en": " Reply STOP to opt out.", "fr": " Répondez STOP pour vous désabonner."}  # carriers look for the word STOP
SMS_FOOTER = SMS_FOOTERS["en"]


def sms_footer(tenant: Tenant, patient_id: uuid.UUID | None = None) -> str:
    """The opt-out line. A patient cannot reply to a sender name, so such a text carries a web link instead.
    patient_id None gives the line for a preview, with no real link."""
    if not is_sender_name(tenant.sms_from_number):
        return SMS_FOOTERS[tenant_lang(tenant)]
    token = unsubscribe.make_token(tenant.id, patient_id, "sms") if patient_id else "…"
    return f" STOP : {unsubscribe.links(token)['page']}"


def _day_allowed(day) -> bool:
    """The EU server serves French clinics: no marketing text on a Sunday or a French public holiday."""
    return get_settings().region != "eu" or (day.weekday() != 6 and not is_holiday(day))


def _quiet_until(tenant: Tenant, now: datetime, marketing_text: bool = True) -> datetime | None:
    """None when sending is allowed now. Otherwise the next 9am in the clinic's timezone on an allowed day.
    marketing_text False (an email, or an answer to the patient's own text): only the night hours apply."""
    local = now.astimezone(ZoneInfo(tenant.timezone))
    allowed = _day_allowed if marketing_text else (lambda day: True)
    if QUIET_START <= local.hour < QUIET_END and allowed(local.date()):
        return None
    nxt = local.replace(hour=QUIET_START, minute=0, second=0, microsecond=0)
    if local.hour >= QUIET_START:
        nxt += timedelta(days=1)
    while not allowed(nxt.date()):
        nxt += timedelta(days=1)
    return nxt.astimezone(timezone.utc)


def quiet_hours_delay(tenant: Tenant, when: datetime, marketing_text: bool = True) -> datetime:
    """`when`, or the next 9am in the clinic's time zone when `when` falls in quiet hours."""
    return _quiet_until(tenant, when, marketing_text) or when


def is_valid_email(address: str | None) -> bool:
    if not address or len(address) > 320:
        return False
    from email_validator import EmailNotValidError, validate_email

    try:
        validate_email(address.strip(), check_deliverability=False, test_environment=True)
    except EmailNotValidError:
        return False
    return True


def messaged_recently(db: Session, tenant: Tenant, patient_ids: list[uuid.UUID], now: datetime) -> set[uuid.UUID]:
    """Patients the weekly limit would block right now (same rule as the send-time check)."""
    if not patient_ids:
        return set()
    limit = int(tenant_setting(tenant, "max_messages_per_patient_per_7d"))
    rows = db.execute(select(Message.patient_id, func.count()).where(
        Message.patient_id.in_(patient_ids), Message.direction == "out", Message.status != "failed",
        Message.created_at >= now - timedelta(days=7)).group_by(Message.patient_id)).all()
    return {pid for pid, n in rows if n >= limit}


def check_eligibility(db: Session, tenant: Tenant, patient, channel: str, now: datetime, conversational: bool = False,
                      campaign_id: uuid.UUID | None = None) -> str | None:
    """Return a block reason, or None when the message may go out."""
    flagged = patients.suppression(db, patient.id, now)
    if flagged == "erasure" or (flagged and not conversational):  # staff may still answer a patient the clinic flagged
        return "do_not_contact"
    if channel == "sms":
        if patient.sms_opted_out_at is not None or not patient.sms_opt_in:
            return "no_sms_consent"
        if patients.opted_out(db, tenant.id, "sms", patient.phone):
            return "no_sms_consent"
        if not patient.phone:
            return "no_phone_number"
    elif channel == "email":
        if patient.email_opted_out_at is not None or not patient.email_opt_in:
            return "no_email_consent"
        if patients.opted_out(db, tenant.id, "email", patient.email):
            return "no_email_consent"
        if email_config.live() and not email_config.email_settings(tenant)["postal_address"]:
            return "email_not_configured"  # CAN-SPAM: every marketing email needs the clinic's postal address
        if not is_valid_email(patient.email):
            return "no_email_address"
    if conversational:
        return None  # an answer to the patient's own message does not count toward the marketing limit
    limit = int(tenant_setting(tenant, "max_messages_per_patient_per_7d"))
    q = select(func.count()).select_from(Message).where(
        Message.patient_id == patient.id, Message.direction == "out", Message.status != "failed",
        Message.created_at >= now - timedelta(days=7))
    if campaign_id is not None:  # the text and the email of one campaign count as one contact, not as two
        q = q.where(Message.action_id.is_(None) | Message.action_id.not_in(
            select(actions.Action.id).where(actions.Action.campaign_id == campaign_id)))
    if (db.scalar(q) or 0) >= limit:
        return "frequency_limit"
    return None


def destination(tenant: Tenant, patient, channel: str) -> tuple[str | None, str]:
    """Where a message really goes, and a label to put in front of it.

    Demo mode (per clinic, in Settings) sends every text and email to the clinic's demo contacts instead of
    the patient. A missing demo contact means "do not send": never the real patient.
    """
    demo = demo_mode(tenant)
    if not demo["enabled"]:
        return (patient.phone if channel == "sms" else patient.email), ""
    to = demo["phone"] if channel == "sms" else demo["email"]
    return to, f"[Demo · {patient.full_name}] "


# A patient who already has a visit booked does not need these.
ASKS_TO_BOOK = ("outreach", "reactivation", "recall", "nurture_reminder", "nurture_followup")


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
    if sending_paused(tenant):  # approved in the same moment as the pause
        actions.hold(db, action)
        return "paused"

    reason = check_eligibility(db, tenant, patient, action.channel, now, conversational=action.kind == "reply",
                               campaign_id=action.campaign_id)
    if reason is None and action.kind in ASKS_TO_BOOK and patient.next_appt_at is not None and patient.next_appt_at > now:
        reason = "already_booked"
    key = f"action-{action.id}-{action.channel}"
    msg = db.scalar(select(Message).where(Message.idempotency_key == key))
    if reason is None and msg is None:  # not handed to the provider before
        reason = templates.send_problem(db, action, tenant.name)
        if reason == "template_retired":  # approved by staff, then the template was taken out: pick again, staff look again
            actions.back_to_review(db, action)
            audit.record(db, tenant.id, "template_retired", "message withdrawn, a new one is on the card",
                         status="queued", patient_id=patient.id, action_id=action.id)
            templates.write_action(db, action.id, now)
            return "picked_again"
    if reason:
        actions.mark_blocked(db, action, reason)
        return f"blocked:{reason}"
    to, demo_label = destination(tenant, patient, action.channel)
    if demo_mode(tenant)["enabled"] and not to:
        reason = "demo_no_phone" if action.channel == "sms" else "demo_no_email"
        actions.mark_blocked(db, action, reason)  # demo mode on but no demo contact: never fall back to the patient
        return f"blocked:{reason}"
    # Quiet hours protect patients, not the demo phone. The owner can also switch them off for tests (Settings).
    # A campaign message also waits for the morning instead of failing.
    if (action.channel == "sms" or action.kind == "bulk_email") and not demo_label and not quiet_hours_off(tenant):
        later = _quiet_until(tenant, now, action.channel == "sms" and action.kind != "reply")
        if later:
            actions.reschedule_send(db, action, later)
            audit.record(db, tenant.id, "rescheduled", "SMS held for quiet hours",
                         status="queued", patient_id=patient.id, action_id=action.id)
            return "rescheduled"

    if msg is not None and msg.status in ("sent", "delivered"):
        actions.mark_sent(db, action)
        return "noop"
    provider = get_sms_provider() if action.channel == "sms" else get_email_provider()
    body = demo_label + (action.draft_body or "")
    subject = demo_label + (action.draft_subject or (f"Un message de {tenant.name}" if tenant_lang(tenant) == "fr" else f"A note from {tenant.name}"))
    extra: dict = {}
    if action.channel == "sms":
        body += sms_footer(tenant, patient.id)
    else:
        es = email_config.email_settings(tenant)
        if action.kind == "bulk_email":
            # The campaign already wrote the whole message: the clinic's address and the unsubscribe link are in it.
            d = (action.drafts or {}).get("email") or {}
            extra = {"own_unsubscribe": True, "headers": d.get("headers") or None,
                     "html": (f"<p>{demo_label}</p>" if demo_label else "") + d["html"] if d.get("html") else None}
        else:
            body += f"\n\n{es['from_name']}\n{es['postal_address'] or tenant.location}"
    if msg is None:
        msg = Message(tenant_id=tenant.id, patient_id=patient.id, action_id=action.id, channel=action.channel,
                      direction="out", body=body, subject=subject if action.channel == "email" else None,
                      provider=provider.name,
                      status="queued", idempotency_key=key)
        db.add(msg)
    db.commit()  # save 'queued' before the call

    try:
        if action.channel == "sms":
            pid = provider.send(to, body, tenant.sms_from_number)
        else:
            pid = provider.send(to, subject, body, es["from_name"], es["from_email"], **extra)
    except ProviderError as exc:
        if not exc.permanent:
            emit("send_retry", severity="WARNING", tenant_id=tenant.id, ref=action.id, channel=action.channel, error=exc)
            reported(exc)
            raise  # queue retries
        emit("send_failed", tenant_id=tenant.id, ref=action.id, channel=action.channel, error=exc)
        msg.status, msg.error = "failed", str(exc)[:200]
        actions.mark_failed(db, action, str(exc))
        return "failed"

    msg.status, msg.provider_message_id, msg.updated_at = "sent", pid, now
    actions.mark_sent(db, action)
    audit.record(db, tenant.id, "message_sent",
                 f"{action.channel.upper()} sent" + (" to the demo contact (demo mode)" if demo_label else ""),
                 status="sent", actor_type="system", patient_id=patient.id, action_id=action.id,
                 meta={"provider": provider.name})
    return "sent"


# ---------- inbound ----------

AUTO_REPLY_BY = "auto-reply (AI)"
AUTO_REPLIES_PER_DAY = 3  # most auto-replies one patient gets in 24 hours
HELP_TEXTS = {
    "en": "{clinic}: reply here and our team will help you. Reply STOP to opt out. Msg and data rates may apply.",
    "fr": "{clinic} : répondez ici et notre équipe vous aidera. Répondez STOP pour vous désabonner. Des frais de messages et de données peuvent s'appliquer.",
}


def auto_reply_enabled(tenant: Tenant) -> bool:
    """Per clinic. Off unless an owner turned it on, and never while patient texts may not go to the AI."""
    return ai_agent.patient_data_allowed() and bool((tenant.settings or {}).get("sms_auto_reply", False))


def record_inbound_sms(db: Session, to_number: str, from_number: str, body: str, provider_message_id: str) -> str:
    """Save a patient's text. Commands (STOP, HELP, START) are handled here by code. Everything else is queued for the agent."""
    tenant = get_tenant_by_sms_number(db, to_number)
    if tenant is None:
        return "unknown_number"
    if db.scalar(select(Message.id).where(Message.provider_message_id == provider_message_id)):
        return "duplicate"
    patient = patients.find_patient_by_phone(db, tenant.id, from_number)
    demo = demo_mode(tenant)
    if demo["enabled"] and demo["phone"] and from_number == demo["phone"]:
        # Demo mode: a text from the demo phone is the reply of the patient we last texted there.
        last = db.scalar(select(Message).where(Message.tenant_id == tenant.id, Message.channel == "sms",
                                               Message.direction == "out").order_by(Message.created_at.desc()).limit(1))
        patient = patients.get_patient(db, tenant.id, last.patient_id) if last else patient
    if patient is None or patient.anonymised_at is not None:
        intent = ai_agent.keyword_intent(body)
        if intent == "opt_out":
            patients.opt_out(db, tenant.id, "sms", from_number, "reply")  # covers a record imported later
        elif intent == "opt_in":
            patients.lift_opt_out(db, tenant.id, "sms", from_number)
        return "unknown_patient"
    msg = Message(tenant_id=tenant.id, patient_id=patient.id, channel="sms", direction="in", body=body[:2000],
                  provider="twilio", provider_message_id=provider_message_id, status="received")
    db.add(msg)
    db.flush()
    audit.history(db, tenant.id, patient.id, "reply", key=f"reply:{msg.id}", meta={"message_id": str(msg.id)})

    command = ai_agent.keyword_intent(body)
    if command:
        msg.sentiment = "neutral"  # STOP, START and HELP are commands, not opinions
    if command == "opt_out":
        patients.mark_sms_opted_out(db, patient.id)
        msg.status = "processed"
        audit.record(db, tenant.id, "reply_received", "opted out of SMS", status="replied",
                     actor_type="patient", patient_id=patient.id)
        return "opted_out"
    if command == "opt_in":
        patients.mark_sms_opted_in(db, patient.id)
        msg.status = "processed"
        audit.record(db, tenant.id, "reply_received", "opted back in to SMS", status="replied",
                     actor_type="patient", patient_id=patient.id)
        return "opted_in"
    if command == "help":
        msg.status = "processed"
        _send_help(db, tenant, patient)
        return "help"

    enqueue(get_settings().queue_ai, "/internal/inbound/process", {"message_id": str(msg.id)}, task_id=f"inbound-{msg.id}")
    return "queued"


def _send_help(db: Session, tenant: Tenant, patient) -> None:
    """The HELP answer is required by carriers. It does not depend on the AI or on the auto-reply switch."""
    text = HELP_TEXTS[tenant_lang(tenant)].format(clinic=tenant.name)
    try:
        provider = get_sms_provider()
        to, label = destination(tenant, patient, "sms")
        if not to:
            raise ProviderError("demo mode is on but there is no demo phone", permanent=True)
        pid = provider.send(to, label + text, tenant.sms_from_number)
        status, name = "sent", provider.name
    except ProviderError as exc:
        log.warning("help reply failed: %s", exc)
        emit("send_failed", tenant_id=tenant.id, channel="sms", error=exc)
        pid, status, name = None, "failed", "twilio"
    msg = Message(tenant_id=tenant.id, patient_id=patient.id, channel="sms", direction="out", body=text, provider=name,
                  provider_message_id=pid, status=status)
    db.add(msg)
    db.flush()
    if status == "sent":
        audit.history(db, tenant.id, patient.id, "help_text_sent", meta={"message_id": str(msg.id)})
    audit.record(db, tenant.id, "reply_received", "asked for help, help text sent", status="replied",
                 actor_type="system", patient_id=patient.id)


def _thread(db: Session, patient_id: uuid.UUID, limit: int = 6) -> list[dict]:
    rows = db.scalars(select(Message).where(Message.patient_id == patient_id, Message.channel == "sms")
                      .order_by(Message.created_at.desc()).limit(limit)).all()
    return [{"from": "patient" if m.direction == "in" else "clinic", "text": m.body[:300]} for m in reversed(rows)]


def _auto_replies_today(db: Session, patient_id: uuid.UUID, now: datetime) -> int:
    return db.scalar(select(func.count()).select_from(actions.Action).where(
        actions.Action.patient_id == patient_id, actions.Action.kind == "reply",
        actions.Action.approved_by == AUTO_REPLY_BY, actions.Action.created_at >= now - timedelta(hours=24))) or 0


def waiting_inbound(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> list[Message]:
    """The patient's texts after the clinic's last text to them: what nobody has answered yet. Oldest first."""
    last_out = db.scalar(select(func.max(Message.created_at)).where(
        Message.tenant_id == tenant_id, Message.patient_id == patient_id, Message.channel == "sms", Message.direction == "out"))
    q = select(Message).where(Message.tenant_id == tenant_id, Message.patient_id == patient_id,
                              Message.channel == "sms", Message.direction == "in").order_by(Message.created_at)
    if last_out is not None:
        q = q.where(Message.created_at > last_out)
    return list(db.scalars(q))


def resolve_conversation(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID, user_email: str) -> dict:
    """Staff handled the 'needs a person' card. Close it. Where the agent may read patient texts, it then answers the
    patient's newest unanswered one; without it, handing the text back would only open the same card again.

    The agent reads the whole recent thread, so one new draft covers all the texts that piled up. A card that was
    already closed is an error, so a double click does nothing twice.
    """
    closed = actions.resolve_followup(db, tenant_id, patient_id, user_email)
    if not closed:
        raise LookupError("nothing to resolve")
    pending = [m for m in waiting_inbound(db, tenant_id, patient_id) if m.status != "received"]
    latest = pending[-1] if pending and ai_agent.patient_data_allowed() else None
    if latest is not None:
        latest.status = "received"  # process_inbound only handles 'received'
    db.commit()  # the worker must see the card closed and the message ready before it starts
    if latest is not None:
        enqueue(get_settings().queue_ai, "/internal/inbound/process", {"message_id": str(latest.id), "again": True},
                task_id=f"inbound-{latest.id}-again-{uuid.uuid4().hex[:6]}")
    return {"resolved": closed, "waiting": len(pending), "reprocessing": latest is not None}


class StaffTextError(Exception):
    """A staff text could not be sent. The message says why, in words a clinic person can read."""


def send_staff_text(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID, text: str, user_email: str,
                    confirm_medicine: bool = False) -> Message:
    """Send a text that a staff member typed. It goes out now, through the same consent, quiet-hours and demo-mode rules."""
    text = (text or "").strip()
    if not text or len(text) > 1000:
        raise StaffTextError("The message must be 1 to 1000 characters.")
    tenant = get_tenant(db, tenant_id)
    patient = patients.get_patient(db, tenant_id, patient_id)
    now = datetime.now(timezone.utc)
    if sending_paused(tenant):
        raise StaffTextError(actions.PAUSED)
    reason = check_eligibility(db, tenant, patient, "sms", now, conversational=True)
    if reason:
        raise StaffTextError(f"This patient cannot get a text ({reason.replace('_', ' ')}).")
    to, label = destination(tenant, patient, "sms")
    if not to:
        raise StaffTextError("Demo mode is on but there is no demo phone number. Add one in Settings.")
    if not label and not quiet_hours_off(tenant) and _quiet_until(tenant, now):
        days = ", on Sundays or on French public holidays" if get_settings().region == "eu" else ""
        raise StaffTextError(f"Quiet hours: the clinic cannot text patients between {QUIET_END}:00 and {QUIET_START}:00{days}. Try again later.")
    medicine = medicine_named(text, ignore=tenant.name)
    if medicine and not confirm_medicine:
        raise MedicineNamed(medicine)
    provider = get_sms_provider()
    body = text + sms_footer(tenant, patient.id)
    try:
        pid = provider.send(to, label + body, tenant.sms_from_number)
    except ProviderError as exc:
        log.warning("staff text failed: %s", exc)
        emit("send_failed", tenant_id=tenant.id, channel="sms", error=exc)
        raise StaffTextError("The text provider refused this message. Nothing was sent.") from exc
    action = actions.record_staff_message(db, patient, text, user_email)
    if medicine:
        audit.record(db, tenant.id, "medicine_confirmed", f"Sent with a medicine name ({medicine})",
                     actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=action.id)
    msg = Message(tenant_id=tenant.id, patient_id=patient.id, action_id=action.id, channel="sms", direction="out", body=body,
                  provider=provider.name, provider_message_id=pid, status="sent")
    db.add(msg)
    audit.record(db, tenant.id, "message_sent",
                 "SMS typed and sent by staff" + (" to the demo contact (demo mode)" if label else ""),
                 status="sent", actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=action.id,
                 meta={"provider": provider.name})
    db.commit()
    return msg


def process_inbound(db: Session, message_id: uuid.UUID, again: bool = False) -> str:
    """The reply agent. Runs in the worker. Safe to run twice: a processed message is skipped.

    again=True: staff resolved a 'needs a person' card and the agent now answers a text it saw before.
    The reply is not logged a second time.
    """
    msg = db.get(Message, message_id)
    if msg is None:
        raise LookupError("message not found")
    if msg.status != "received":
        return "noop"
    tenant = get_tenant(db, msg.tenant_id)
    patient = patients.get_patient(db, msg.tenant_id, msg.patient_id)
    msg.status = "processed"
    body = msg.body

    analysis = ai_agent.classify_reply(body)
    if not again:
        msg.sentiment = analysis.sentiment
        actions.mark_replied(db, tenant.id, patient.id)
        audit.record(db, tenant.id, "reply_received", f"reply received ({analysis.intent.replace('_', ' ')})",
                     status="replied", actor_type="patient", patient_id=patient.id, meta={"sentiment": analysis.sentiment})

    if analysis.intent == "other":
        return "recorded"  # "thanks", "ok": no answer, so two systems never talk to each other forever

    draft = None
    if analysis.intent in ("booking_request", "question"):
        draft = ai_agent.draft_reply({
            "clinic_name": tenant.name, "booking_url": tenant_setting(tenant, "booking_url") or None,
            "patient_first_name": patient.first_name, "main_treatment": patient.main_treatment,
            "patient_message": body[:1000], "recent_messages": _thread(db, patient.id), "language": tenant_lang(tenant),
            "brand_guide": brand.style_guide(brand.get_voice(db, tenant.id), tenant.name, tenant_lang(tenant)),
        })
    if draft is not None and not draft.needs_human:
        return _reply_card(db, tenant, patient, analysis, body, draft)
    return _escalate(db, tenant, patient, analysis, draft, body)


def _reply_card(db: Session, tenant: Tenant, patient, analysis, body: str, draft) -> str:
    """An SMS reply the agent is allowed to send. With auto-reply on it goes out at once. Otherwise staff approve it."""
    now = datetime.now(timezone.utc)
    a = actions.create_action(db, patient, "reply", source="reply", priority=90, channel="sms",
                              context=f'Patient wrote: "{body[:160]}"')
    if a is None:
        audit.record(db, tenant.id, "reply_pending", "a reply is already waiting", patient_id=patient.id)
        return "recorded"
    actions.apply_draft(db, a, action_text="SMS reply to the patient", body=draft.sms, subject=None, call_script=None,
                        sentiment=analysis.sentiment, channel="sms", model=get_settings().gemini_model, fallback=False)
    if (auto_reply_enabled(tenant) and not sending_paused(tenant)
            and _auto_replies_today(db, patient.id, now) < AUTO_REPLIES_PER_DAY):
        actions.approve(db, tenant.id, a.id, AUTO_REPLY_BY)
        audit.record(db, tenant.id, "auto_reply", "AI reply sent without approval (auto-reply is on)",
                     status="sent", actor_type="system", patient_id=patient.id, action_id=a.id)
        return "auto_replied"
    return "draft_ready"


def _escalate(db: Session, tenant: Tenant, patient, analysis, draft, text: str) -> str:
    """A person must answer: complaints, sensitive topics, unclear messages, or an AI that could not write a reply."""
    complaint = analysis.intent == "complaint"
    said = analysis.summary if ai_agent.patient_data_allowed() else f'Patient wrote: "{" ".join(text.split())[:160]}"'
    a = actions.create_action(
        db, patient, "reply_followup", source="reply", priority=95 if complaint else 85, channel="call",
        badge_type="recovery" if complaint else ("critical" if analysis.intent == "booking_request" else "high"),
        badge_label="Recovery" if complaint else ("Critical" if analysis.intent == "booking_request" else "High"),
        variant="recovery" if complaint else "standard", context=said)
    if a is None:
        return "recorded"
    note = f" Suggested reply: {draft.sms}" if draft is not None and draft.sms else ""
    actions.apply_draft(
        db, a, action_text="Call or text the patient back today" if not complaint else "Personal call to resolve the concern",
        body=said + note, subject=None,
        call_script="Read the patient's reply first. Thank them, answer the question or concern, and offer a time to book.",
        sentiment=analysis.sentiment, channel="call", model="reply-classifier", fallback=False)
    audit.record(db, tenant.id, "escalation", f"reply needs a human ({analysis.intent.replace('_', ' ')})",
                 status="escalated", patient_id=patient.id, action_id=a.id)
    return "escalated"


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
    if status == "delivered":
        whatsapp.price_delivered(db, msg, msg.updated_at)
        audit.history(db, msg.tenant_id, msg.patient_id, "delivered", key=f"delivered:{msg.id}",
                      action_id=msg.action_id, meta={"message_id": str(msg.id)})
    if status == "failed":
        emit("delivery_failed", tenant_id=msg.tenant_id, ref=msg.id, channel=msg.channel, error=error)
        audit.record(db, msg.tenant_id, "delivery_failed", "Message could not be delivered", status="escalated",
                     patient_id=msg.patient_id, action_id=msg.action_id)
    return True


SENTIMENTS = ("positive", "neutral", "negative")


def set_sentiment(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID, message_id: uuid.UUID, sentiment: str,
                  user_email: str) -> None:
    """Staff correct how a reply was read."""
    if sentiment not in SENTIMENTS:
        raise ValueError("Unknown sentiment")
    msg = db.get(Message, message_id)
    if msg is None or msg.tenant_id != tenant_id or msg.patient_id != patient_id or msg.direction != "in":
        raise LookupError("reply not found")
    if msg.sentiment == sentiment:
        return
    audit.record(db, tenant_id, "sentiment_corrected", f"Reply marked as {sentiment}", actor_type="user",
                 actor_id=user_email, patient_id=patient_id,
                 meta={"message_id": str(msg.id), "from": msg.sentiment, "to": sentiment})
    msg.sentiment = sentiment
    db.flush()


def record_email_unsubscribe(db: Session, provider_message_id: str) -> None:
    msg = db.scalar(select(Message).where(Message.provider_message_id == provider_message_id.split(".")[0]))
    if msg:
        patients.mark_email_opted_out(db, msg.patient_id, source="provider")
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
