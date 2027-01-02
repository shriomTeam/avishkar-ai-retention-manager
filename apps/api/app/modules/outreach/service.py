"""Outreach execution: revalidate, send, record, and handle inbound replies and delivery status."""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.events import emit, reported
from app.core.holidays_fr import is_holiday
from app.core.message_rules import OPT_OUT_LINES, MedicineNamed, medicine_named
from app.core.tasks import enqueue
from app.modules import actions, ai_agent, audit, brand, patients, templates, whatsapp, whatsapp_send
from app.modules.outreach import email_config, unsubscribe
from app.modules.outreach.models import Message
from app.modules.outreach.providers import get_email_provider, get_sms_provider
from app.modules.tenancy import (
    Tenant,
    demo_mode,
    get_tenant,
    get_tenant_by_sms_number,
    get_tenant_by_whatsapp_number,
    is_sender_name,
    quiet_hours_off,
    sending_paused,
    tenant_lang,
    tenant_setting,
)
from app.modules.whatsapp_connect import hold_message_id, remember_revoked, was_revoked

log = logging.getLogger(__name__)

QUIET_START, QUIET_END = 9, 21  # TCPA: no texts before 8am or after 9pm local. We use a 9am to 9pm window.
SMS_FOOTERS = OPT_OUT_LINES
SMS_FOOTER = SMS_FOOTERS["en"]
TEXT_CHANNELS = ("sms", "whatsapp")  # both reach the patient's phone, and patients answer on both
CHANNEL_LABEL = {"sms": "SMS", "whatsapp": "WhatsApp", "email": "EMAIL"}
PHONE_APP = "whatsapp_phone"  # Message.provider of what the clinic typed in the WhatsApp app on its own phone
ANSWER = "service"  # Message.wa_category of our free answers. A wording Meta approved has the category Meta gave it
DELETED_ON_PHONE = "Message deleted on the clinic's phone"
MARKETING_STOPPED = "Meta 131050"  # the person switched off this business's marketing messages inside WhatsApp
SENDING_FOR = timedelta(minutes=1)  # a call to a provider ends well before this (see the timeouts of the providers)
WHATSAPP_WINDOW = timedelta(hours=24)  # after a patient writes, we may answer in our own words for this long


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


def whatsapp_window_open(db: Session, patient_id: uuid.UUID, now: datetime) -> bool:
    """Did the patient write to us on WhatsApp in the last 24 hours? Only then may we answer with free text."""
    return db.scalar(select(Message.id).where(
        Message.patient_id == patient_id, Message.channel == "whatsapp", Message.direction == "in",
        Message.created_at > now - WHATSAPP_WINDOW).limit(1)) is not None


# What the weekly limit counts: contacts, not messages. Everything one campaign sends a patient is one contact, and so is
# everything approved together from one card (the text, the email and the WhatsApp message).
CONTACT = func.coalesce(actions.Action.campaign_id, actions.Action.send_id, actions.Action.id)
LIMIT_DAYS = timedelta(days=7)


def _contacts(*columns):
    """SELECT the given columns over the messages that count toward the weekly limit. Failed ones do not, and neither do answers
    to the patient: a reply, the HELP text (the only message without a card), and what staff typed within 7 days after the
    patient wrote. Staff writing to a patient who did not write is a contact like any other."""
    wrote = aliased(Message)
    answered = select(wrote.id).where(
        wrote.patient_id == Message.patient_id, wrote.direction == "in", wrote.created_at <= Message.created_at,
        wrote.created_at >= Message.created_at - LIMIT_DAYS).correlate(Message).exists()
    return select(*columns).select_from(Message).join(actions.Action, actions.Action.id == Message.action_id).where(
        Message.direction == "out", Message.status != "failed", actions.Action.kind != "reply",
        (actions.Action.kind != "staff_message") | ~answered)


def messaged_recently(db: Session, tenant: Tenant, patient_ids: list[uuid.UUID], now: datetime) -> set[uuid.UUID]:
    """Patients the weekly limit would block right now (same rule as the send-time check)."""
    if not patient_ids:
        return set()
    limit = int(tenant_setting(tenant, "max_messages_per_patient_per_7d"))
    rows = db.execute(_contacts(Message.patient_id, func.count(CONTACT.distinct())).where(
        Message.patient_id.in_(patient_ids), Message.created_at >= now - LIMIT_DAYS).group_by(Message.patient_id)).all()
    return {pid for pid, n in rows if n >= limit}


def check_eligibility(db: Session, tenant: Tenant, patient, channel: str, now: datetime, conversational: bool = False,
                      contact: uuid.UUID | None = None) -> str | None:
    """Return a block reason, or None when the message may go out. `contact` is the contact this message belongs to (see
    CONTACT): what already went out as part of it does not stop the rest."""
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
    elif channel == "whatsapp":
        if not tenant.whatsapp_from_number:
            return "whatsapp_not_connected"
        if patients.opted_out(db, tenant.id, "whatsapp", patient.phone):
            return "no_whatsapp_consent"
        if whatsapp_send.needs_reconnect(db, tenant):
            return "whatsapp_needs_reconnect"
        if whatsapp_send.not_routed(db, tenant):
            return "whatsapp_not_connected"
        if conversational:  # the patient wrote first, so there is nothing to agree to: only a STOP and Meta's 24 hours count
            if patient.whatsapp_opted_out_at is not None:
                return "no_whatsapp_consent"
            if not patient.phone:
                return "no_phone_number"
            if not whatsapp_window_open(db, patient.id, now):
                return "whatsapp_window_closed"
        elif reason := actions.whatsapp_block(patient, tenant):
            return reason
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
    q = _contacts(func.count(CONTACT.distinct())).where(
        Message.patient_id == patient.id, Message.created_at >= now - LIMIT_DAYS)
    if contact is not None:
        q = q.where(CONTACT != contact)
    if (db.scalar(q) or 0) >= limit:
        return "frequency_limit"
    return None


def destination(tenant: Tenant, patient, channel: str) -> tuple[str | None, str]:
    """Where a message really goes, and a label to put in front of it.

    Demo mode (per clinic, in Settings) sends every text, WhatsApp message and email to the clinic's demo contacts instead of
    the patient. A missing demo contact means "do not send": never the real patient.
    """
    demo = demo_mode(tenant)
    if not demo["enabled"]:
        return (patient.phone if channel in TEXT_CHANNELS else patient.email), ""
    to = demo["phone"] if channel in TEXT_CHANNELS else demo["email"]
    return to, f"[Demo · {patient.full_name}] "


# A patient who already has a visit booked does not need these.
ASKS_TO_BOOK = ("outreach", "reactivation", "recall", "nurture_reminder", "nurture_followup")


def send_action(db: Session, action_id: uuid.UUID, now: datetime | None = None) -> str:
    """Send one approved action. Safe to call twice. Returns a short result code.

    Commits twice on purpose: the message row must be saved before the provider is called. A text or WhatsApp message is
    'sending' from then on. A retry that finds it so knows that an earlier try ended without an answer, and does not send again.
    """
    now = now or datetime.now(timezone.utc)
    action = actions.get_action(db, action_id)
    if action is None:
        raise LookupError("action not found")
    if action.status != "approved":
        return "noop"  # already sent, blocked or cancelled: a duplicate task is harmless
    key = f"action-{action.id}-{action.channel}"
    msg = db.scalar(select(Message).where(Message.idempotency_key == key))
    if msg is not None and msg.status in ("sending", "unconfirmed", "sent", "delivered"):  # it left already, whatever the rules say now
        return _settle(db, action, msg)
    tenant = get_tenant(db, action.tenant_id)
    patient = patients.get_patient(db, action.tenant_id, action.patient_id)
    if sending_paused(tenant):  # approved in the same moment as the pause
        actions.hold(db, action)
        return "paused"

    reason = check_eligibility(db, tenant, patient, action.channel, now, conversational=action.kind == "reply",
                               contact=action.campaign_id or action.send_id or action.id)
    if reason is None and action.kind in ASKS_TO_BOOK and patient.next_appt_at is not None and patient.next_appt_at > now:
        reason = "already_booked"
    if reason is None and msg is None:  # not handed to the provider before
        reason = templates.send_problem(db, action, tenant.name)
        if reason == "template_retired" and action.source != "campaign":  # approved by staff, then the template was taken out: pick again, staff look again
            actions.back_to_review(db, action)
            audit.record(db, tenant.id, "template_retired", "message withdrawn, a new one is on the card",
                         status="queued", patient_id=patient.id, action_id=action.id)
            templates.write_action(db, action.id, now)
            return "picked_again"
    if reason == "whatsapp_not_connected" and whatsapp_send.passing_fault(db, tenant):
        actions.reschedule_send(db, action, now + whatsapp_send.RETRY_SOON)  # it stays approved, and is checked again
        return "held"
    if reason:
        actions.mark_blocked(db, action, reason)
        return f"blocked:{reason}"
    to, demo_label = destination(tenant, patient, action.channel)
    if demo_mode(tenant)["enabled"] and not to:
        reason = "demo_no_phone" if action.channel in TEXT_CHANNELS else "demo_no_email"
        actions.mark_blocked(db, action, reason)  # demo mode on but no demo contact: never fall back to the patient
        return f"blocked:{reason}"
    # Quiet hours protect patients, not the demo phone. The owner can also switch them off for tests (Settings).
    # A campaign message also waits for the morning instead of failing.
    if (action.channel in TEXT_CHANNELS or action.kind == "bulk_email") and not demo_label and not quiet_hours_off(tenant):
        later = _quiet_until(tenant, now, action.channel in TEXT_CHANNELS and action.kind != "reply")
        if later:
            actions.reschedule_send(db, action, later)
            audit.record(db, tenant.id, "rescheduled", f"{CHANNEL_LABEL[action.channel]} held for quiet hours",
                         status="queued", patient_id=patient.id, action_id=action.id)
            return "rescheduled"

    # WhatsApp: the message we start is the wording Meta approved, so not even the demo label can be added to it.
    wording = templates.whatsapp_message(db, action) if action.channel == "whatsapp" and actions.uses_template(action) else None
    content, category = wording or (None, ANSWER)
    if action.channel == "whatsapp" and content is None and action.kind != "reply":
        actions.mark_blocked(db, action, "no_approved_template")
        return "blocked:no_approved_template"
    # Marketing stopped in WhatsApp: a utility message and an answer still go out, an offer does not.
    if content and category != "utility" and patients.whatsapp_offers_stopped(db, patient):
        actions.mark_blocked(db, action, "whatsapp_offers_stopped")
        return "blocked:whatsapp_offers_stopped"
    provider = whatsapp_send.gateway(db, tenant) if action.channel == "whatsapp" else get_sms_provider() if action.channel == "sms" else get_email_provider()
    body = ("" if content else demo_label) + (action.draft_body or "")
    subject = demo_label + (action.draft_subject or (f"Un message de {tenant.name}" if tenant_lang(tenant) == "fr" else f"A note from {tenant.name}"))
    extra: dict = {}
    if action.channel == "sms":
        body += sms_footer(tenant, patient.id)
    elif content:
        body += SMS_FOOTERS[tenant_lang(tenant)]  # part of the wording Meta approved, so never the web link
    elif action.channel == "email":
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
                      provider=provider.name, status="queued", idempotency_key=key,
                      wa_category=category if action.channel == "whatsapp" else None)
        db.add(msg)
    if action.channel in TEXT_CHANNELS:
        msg.status, msg.updated_at = "sending", datetime.now(timezone.utc)
    db.commit()  # saved before the call

    try:
        if action.channel == "sms":
            pid = provider.send(to, body, tenant.sms_from_number)
        elif action.channel == "whatsapp":
            pid = provider.send(to, tenant.whatsapp_from_number, body=body, content=content, ref=str(msg.id))
        else:
            pid = provider.send(to, subject, body, es["from_name"], es["from_email"], **extra)
    except ProviderError as exc:
        if exc.unconfirmed:
            emit("send_unconfirmed", severity="WARNING", tenant_id=tenant.id, ref=action.id, channel=action.channel, error=exc)
            db.refresh(msg, with_for_update=True)  # a receipt can be faster than our own answer
            if msg.status == "sending":
                msg.error = str(exc)[:200]
                return _unconfirmed(db, action, msg)
            return _settle(db, action, msg)
        if not exc.permanent:
            if msg.status == "sending":  # it surely did not go out: the next try may send it
                msg.status = "queued"
                db.commit()
            emit("send_retry", severity="WARNING", tenant_id=tenant.id, ref=action.id, channel=action.channel, error=exc)
            reported(exc)
            raise  # queue retries
        emit("send_failed", tenant_id=tenant.id, ref=action.id, channel=action.channel, error=exc)
        msg.status, msg.error = "failed", str(exc)[:200]
        if action.channel == "whatsapp" and whatsapp_send.needs_reconnect(db, tenant):  # the token was refused just now
            actions.mark_blocked(db, action, "whatsapp_needs_reconnect")
            return "blocked:whatsapp_needs_reconnect"
        if str(exc) == MARKETING_STOPPED:
            _marketing_stopped(db, msg)
        actions.mark_failed(db, action, str(exc))
        return "failed"

    db.refresh(msg, with_for_update=True)  # a receipt can be faster than our own answer
    if msg.status not in ("delivered", "failed"):
        msg.status = "sent"
    msg.provider_message_id, msg.updated_at = pid, now
    actions.mark_sent(db, action)
    if msg.channel == "whatsapp" and msg.status == "failed":  # the receipt was faster than our own answer
        actions.fail_campaign_send(db, action.id, msg.error or "unknown")
    audit.record(db, tenant.id, "message_sent",
                 f"{CHANNEL_LABEL[action.channel]} sent" + (" to the demo contact (demo mode)" if demo_label else ""),
                 status="sent", actor_type="system", patient_id=patient.id, action_id=action.id,
                 meta={"provider": provider.name})
    return "sent"


def _unconfirmed(db: Session, action, msg: Message) -> str:
    msg.status, msg.updated_at = "unconfirmed", datetime.now(timezone.utc)
    actions.mark_sent(db, action)
    actions.mark_unconfirmed(db, action, CHANNEL_LABEL[msg.channel])
    return "unconfirmed"


def _settle(db: Session, action, msg: Message) -> str:
    """An earlier try handed this message to the provider. Bring the card in line with it; never send it again."""
    if msg.status == "sending":
        if msg.updated_at is not None and msg.updated_at > datetime.now(timezone.utc) - SENDING_FOR:
            exc = ProviderError("this message is being sent right now", permanent=False)  # another worker has it: look again later
            reported(exc)
            raise exc
        msg.error = "the sending was interrupted"
        return _unconfirmed(db, action, msg)
    if msg.status == "unconfirmed":
        return _unconfirmed(db, action, msg)
    actions.mark_sent(db, action)
    return "noop"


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
    return _record_inbound(db, get_tenant_by_sms_number(db, to_number), "sms", from_number, body, provider_message_id, "twilio")


def record_inbound_whatsapp(db: Session, to_number: str, from_number: str, body: str, provider_message_id: str) -> str:
    """The same for WhatsApp through Twilio. Numbers come without Twilio's "whatsapp:" in front."""
    return _record_inbound(db, get_tenant_by_whatsapp_number(db, to_number), "whatsapp", from_number, body, provider_message_id, "twilio")


def record_whatsapp_event(db: Session, e: whatsapp_send.Event, provider: str) -> str:
    """Something a WhatsApp provider told us about a clinic's number: a patient's message, one the clinic typed on its own
    phone, or a delivery receipt. Safe to repeat."""
    if e.kind == "status":
        return "status" if update_delivery(db, e.message_id, e.status, e.detail, e.ref) else "unknown_message"
    tenant = whatsapp_send.tenant_by_sender(db, e.sender_ref)
    if tenant is None:
        return "unknown_number"
    if e.kind == "message":
        return _record_inbound(db, tenant, "whatsapp", e.phone, e.text, e.message_id, provider, e.at)
    if e.kind == "phone_revoke":  # only our copy of something the clinic typed itself
        hold_message_id(db, tenant.id, e.message_id)
        remember_revoked(db, tenant.id, e.message_id)  # the message itself may come later
        msg = db.scalar(select(Message).where(Message.tenant_id == tenant.id, Message.provider == PHONE_APP,
                                              Message.provider_message_id == e.message_id))
        if msg is None:
            return "remembered"
        msg.body = DELETED_ON_PHONE
        db.flush()
        return "deleted"
    patient = patients.find_patient_by_phone(db, tenant.id, e.phone)
    if patient is None:
        return "unknown_patient"  # the clinic's phone also holds chats that are not about patients: nothing of them is kept
    hold_message_id(db, tenant.id, e.message_id)
    if db.scalar(select(Message.id).where(Message.provider_message_id == e.message_id)):
        return "duplicate"
    body = DELETED_ON_PHONE if was_revoked(db, tenant.id, e.message_id) else e.text[:2000]
    db.add(Message(tenant_id=tenant.id, patient_id=patient.id, channel="whatsapp", direction="out", body=body,
                   provider=PHONE_APP, provider_message_id=e.message_id, status="sent", created_at=e.at or datetime.now(timezone.utc)))
    db.flush()
    if not waiting_inbound(db, tenant.id, patient.id):  # the patient may have written again since
        actions.close_reply_cards(db, patient, "the clinic's phone")
    audit.record(db, tenant.id, "message_sent", "WhatsApp sent from the clinic's phone", status="sent",
                 actor_type="user", actor_id="the clinic's phone", patient_id=patient.id)
    return "recorded"


def _record_inbound(db: Session, tenant: Tenant | None, channel: str, from_number: str, body: str, provider_message_id: str,
                    provider: str, at: datetime | None = None) -> str:
    """Save a patient's text. Commands (STOP, HELP, START) are handled here by code. Everything else is queued for the agent."""
    if tenant is None:
        return "unknown_number"
    if db.scalar(select(Message.id).where(Message.provider_message_id == provider_message_id)):
        return "duplicate"
    patient = patients.find_patient_by_phone(db, tenant.id, from_number)
    demo = demo_mode(tenant)
    if demo["enabled"] and demo["phone"] and from_number == demo["phone"]:
        # Demo mode: a text from the demo phone is the reply of the patient we last texted there.
        last = db.scalar(select(Message).where(Message.tenant_id == tenant.id, Message.channel == channel,
                                               Message.direction == "out").order_by(Message.created_at.desc()).limit(1))
        patient = patients.get_patient(db, tenant.id, last.patient_id) if last else patient
    if patient is None or patient.anonymised_at is not None:
        intent = ai_agent.keyword_intent(body)
        if intent == "opt_out":
            patients.opt_out(db, tenant.id, channel, from_number, "reply")  # covers a record imported later
        elif intent == "opt_in":
            patients.lift_opt_out(db, tenant.id, channel, from_number)
        return "unknown_patient"
    msg = Message(tenant_id=tenant.id, patient_id=patient.id, channel=channel, direction="in", body=body[:2000],
                  provider=provider, provider_message_id=provider_message_id, status="received", created_at=at or datetime.now(timezone.utc))
    db.add(msg)
    db.flush()
    audit.history(db, tenant.id, patient.id, "reply", key=f"reply:{msg.id}", meta={"message_id": str(msg.id)})

    command = ai_agent.keyword_intent(body)
    if command:
        msg.sentiment = "neutral"  # STOP, START and HELP are commands, not opinions
    if command == "opt_out":
        if channel == "whatsapp":
            patients.mark_whatsapp(db, patient.id, opted_in=False)
        else:
            patients.mark_sms_opted_out(db, patient.id)
        msg.status = "processed"
        audit.record(db, tenant.id, "reply_received", f"opted out of {CHANNEL_LABEL[channel]}", status="replied",
                     actor_type="patient", patient_id=patient.id)
        return "opted_out"
    if command == "opt_in":
        if channel == "whatsapp":
            patients.mark_whatsapp(db, patient.id, opted_in=True)
        else:
            patients.mark_sms_opted_in(db, patient.id)
        msg.status = "processed"
        audit.record(db, tenant.id, "reply_received", f"opted back in to {CHANNEL_LABEL[channel]}", status="replied",
                     actor_type="patient", patient_id=patient.id)
        return "opted_in"
    if command == "help":
        msg.status = "processed"
        _send_help(db, tenant, patient, channel)
        return "help"

    enqueue(get_settings().queue_ai, "/internal/inbound/process", {"message_id": str(msg.id)}, task_id=f"inbound-{msg.id}")
    return "queued"


def _send_free_text(db: Session, tenant: Tenant, channel: str, to: str, body: str, ref: uuid.UUID) -> tuple[str | None, str, str]:
    """Send words nobody approved before: an answer to a patient. Returns (provider message id, provider name, status), where
    the status is "sent", or "unconfirmed" when the provider gave no clear answer. `ref`: the id the message gets here."""
    provider = whatsapp_send.gateway(db, tenant) if channel == "whatsapp" else get_sms_provider()
    try:
        if channel == "whatsapp":
            pid = provider.send(to, tenant.whatsapp_from_number, body=body, ref=str(ref))
        else:
            pid = provider.send(to, body, tenant.sms_from_number)
    except ProviderError as exc:
        if not exc.unconfirmed:
            raise
        emit("send_unconfirmed", severity="WARNING", tenant_id=tenant.id, ref=ref, channel=channel, error=exc)
        return None, provider.name, "unconfirmed"
    return pid, provider.name, "sent"


def _send_help(db: Session, tenant: Tenant, patient, channel: str) -> None:
    """The HELP answer is required by carriers. It does not depend on the AI or on the auto-reply switch."""
    text, mid = HELP_TEXTS[tenant_lang(tenant)].format(clinic=tenant.name), uuid.uuid4()
    try:
        to, label = destination(tenant, patient, channel)
        if not to:
            raise ProviderError("demo mode is on but there is no demo phone", permanent=True)
        pid, name, status = _send_free_text(db, tenant, channel, to, label + text, mid)
    except ProviderError as exc:
        log.warning("help reply failed: %s", exc)
        emit("send_failed", tenant_id=tenant.id, channel=channel, error=exc)
        pid, status, name = None, "failed", whatsapp_send.gateway(db, tenant).name if channel == "whatsapp" else "twilio"
    msg = Message(id=mid, tenant_id=tenant.id, patient_id=patient.id, channel=channel, direction="out", body=text, provider=name,
                  provider_message_id=pid, status=status, wa_category=ANSWER if channel == "whatsapp" else None)
    db.add(msg)
    db.flush()
    if status == "sent":
        audit.history(db, tenant.id, patient.id, "help_text_sent", meta={"message_id": str(msg.id)})
    audit.record(db, tenant.id, "reply_received", "asked for help, help text sent", status="replied",
                 actor_type="system", patient_id=patient.id)


def _thread(db: Session, patient_id: uuid.UUID, limit: int = 6) -> list[dict]:
    rows = db.scalars(select(Message).where(Message.patient_id == patient_id, Message.channel.in_(TEXT_CHANNELS))
                      .order_by(Message.created_at.desc()).limit(limit)).all()
    return [{"from": "patient" if m.direction == "in" else "clinic", "text": m.body[:300]} for m in reversed(rows)]


def _auto_replies_today(db: Session, patient_id: uuid.UUID, now: datetime) -> int:
    return db.scalar(select(func.count()).select_from(actions.Action).where(
        actions.Action.patient_id == patient_id, actions.Action.kind == "reply",
        actions.Action.approved_by == AUTO_REPLY_BY, actions.Action.created_at >= now - timedelta(hours=24))) or 0


def waiting_inbound(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> list[Message]:
    """The patient's texts after the clinic's last text to them: what nobody has answered yet. Oldest first."""
    last_out = db.scalar(select(func.max(Message.created_at)).where(
        Message.tenant_id == tenant_id, Message.patient_id == patient_id, Message.channel.in_(TEXT_CHANNELS), Message.direction == "out"))
    q = select(Message).where(Message.tenant_id == tenant_id, Message.patient_id == patient_id,
                              Message.channel.in_(TEXT_CHANNELS), Message.direction == "in").order_by(Message.created_at)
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


def reply_channel(db: Session, tenant: Tenant, patient_id: uuid.UUID, now: datetime | None = None) -> str:
    """How staff answer this patient: on WhatsApp when the patient last wrote there and Meta's 24 hours are not over, else by text."""
    last = db.scalar(select(Message.channel).where(
        Message.tenant_id == tenant.id, Message.patient_id == patient_id, Message.direction == "in",
        Message.channel.in_(TEXT_CHANNELS)).order_by(Message.created_at.desc()).limit(1))
    if last != "whatsapp" or not tenant.whatsapp_from_number or patients.get_patient(db, tenant.id, patient_id).whatsapp_opted_out_at:
        return "sms"
    return "whatsapp" if whatsapp_window_open(db, patient_id, now or datetime.now(timezone.utc)) else "sms"


def send_staff_text(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID, text: str, user_email: str,
                    channel: str | None = None, confirm_medicine: bool = False) -> Message:
    """Send a text that a staff member typed. It goes out now, through the same consent, quiet-hours and demo-mode rules.
    `channel`: what the page showed them. A message is never moved to another channel behind their back."""
    text = (text or "").strip()
    if not text or len(text) > 1000:
        raise StaffTextError("The message must be 1 to 1000 characters.")
    tenant = get_tenant(db, tenant_id)
    patient = patients.get_patient(db, tenant_id, patient_id)
    now = datetime.now(timezone.utc)
    if sending_paused(tenant):
        raise StaffTextError(actions.PAUSED)
    channel = channel or reply_channel(db, tenant, patient_id, now)
    reason = check_eligibility(db, tenant, patient, channel, now, conversational=True)
    if reason == "whatsapp_window_closed":
        raise StaffTextError("The patient's last WhatsApp message is more than 24 hours old, so WhatsApp does not allow an answer any more. Reload the page to send a text.")
    if reason:
        raise StaffTextError(f"This patient cannot get a text ({reason.replace('_', ' ')}).")
    to, label = destination(tenant, patient, channel)
    if not to:
        raise StaffTextError("Demo mode is on but there is no demo phone number. Add one in Settings.")
    if not label and not quiet_hours_off(tenant) and _quiet_until(tenant, now):
        days = ", on Sundays or on French public holidays" if get_settings().region == "eu" else ""
        raise StaffTextError(f"Quiet hours: the clinic cannot text patients between {QUIET_END}:00 and {QUIET_START}:00{days}. Try again later.")
    medicine = medicine_named(text, ignore=tenant.name)
    if medicine and not confirm_medicine:
        raise MedicineNamed(medicine)
    mid = uuid.uuid4()
    body = text + (sms_footer(tenant, patient.id) if channel == "sms" else "")
    try:
        pid, provider_name, status = _send_free_text(db, tenant, channel, to, label + body, mid)
    except ProviderError as exc:
        db.commit()  # keeps what the refusal told us about the connection (see whatsapp_connect.token_refused)
        log.warning("staff text failed: %s", exc)
        emit("send_failed", tenant_id=tenant.id, channel=channel, error=exc)
        raise StaffTextError("The text provider refused this message. Nothing was sent.") from exc
    action = actions.record_staff_message(db, patient, text, user_email, channel)
    if medicine:
        audit.record(db, tenant.id, "medicine_confirmed", f"Sent with a medicine name ({medicine})",
                     actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=action.id)
    msg = Message(id=mid, tenant_id=tenant.id, patient_id=patient.id, action_id=action.id, channel=channel, direction="out", body=body,
                  provider=provider_name, provider_message_id=pid, status=status, wa_category=ANSWER if channel == "whatsapp" else None)
    db.add(msg)
    if status == "unconfirmed":
        db.flush()
        actions.mark_unconfirmed(db, action, CHANNEL_LABEL[channel])
    else:
        audit.record(db, tenant.id, "message_sent",
                     f"{CHANNEL_LABEL[channel]} typed and sent by staff" + (" to the demo contact (demo mode)" if label else ""),
                     status="sent", actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=action.id,
                     meta={"provider": provider_name})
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
        return _reply_card(db, tenant, patient, analysis, body, draft, msg.channel)
    return _escalate(db, tenant, patient, analysis, draft, body)


def _reply_card(db: Session, tenant: Tenant, patient, analysis, body: str, draft, channel: str) -> str:
    """A reply, on the channel the patient used, that the agent may send. With auto-reply on it goes out at once. Otherwise staff approve it."""
    now = datetime.now(timezone.utc)
    a = actions.create_action(db, patient, "reply", source="reply", priority=90, channel=channel,
                              context=f'Patient wrote: "{body[:160]}"')
    if a is None:
        audit.record(db, tenant.id, "reply_pending", "a reply is already waiting", patient_id=patient.id)
        return "recorded"
    actions.apply_draft(db, a, action_text=f"{CHANNEL_LABEL[channel]} reply to the patient", body=draft.sms, subject=None, call_script=None,
                        sentiment=analysis.sentiment, channel=channel, model=get_settings().gemini_model, fallback=False)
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


def _by_ref(db: Session, provider_message_id: str, ref: str) -> Message | None:
    """The message we gave this id of our own, when we never learned the provider's id because its answer got lost."""
    try:
        msg = db.get(Message, uuid.UUID(ref), with_for_update=True, populate_existing=True)
    except ValueError:
        return None
    if msg is None or msg.direction != "out" or msg.provider_message_id or msg.status not in ("sending", "unconfirmed"):
        return None
    msg.provider_message_id = provider_message_id
    return msg


def update_delivery(db: Session, provider_message_id: str, status: str, error: str | None = None, ref: str = "") -> bool:
    """Delivery receipts from Twilio, SendGrid and Meta. Never moves a message backwards. `ref`: see _by_ref."""
    msg = db.scalar(select(Message).where(Message.provider_message_id == provider_message_id, Message.direction == "out")) if provider_message_id else None
    if msg is None and provider_message_id and ref:
        msg = _by_ref(db, provider_message_id, ref)
    if msg is None:
        return False
    rank = {"queued": 0, "sent": 1, "delivered": 2, "failed": 3}
    if rank.get(status, 0) <= rank.get(msg.status, 0) and status != "failed":
        return True
    if msg.status == "unconfirmed":
        actions.confirm_sent(db, msg.action_id)
    # Only the first time: Meta repeats receipts, and the patient may have sent START since.
    if status == "failed" and msg.status != "failed" and msg.channel == "whatsapp" and error == MARKETING_STOPPED:
        _marketing_stopped(db, msg)
    msg.status, msg.error, msg.updated_at = status, (error or None), datetime.now(timezone.utc)
    if status == "delivered":
        if msg.provider != PHONE_APP:  # typed on the clinic's own phone: Meta does not charge for it
            whatsapp.price_delivered(db, msg, msg.updated_at)
        audit.history(db, msg.tenant_id, msg.patient_id, "delivered", key=f"delivered:{msg.id}",
                      action_id=msg.action_id, meta={"message_id": str(msg.id)})
    if status == "failed":
        if msg.channel == "whatsapp":
            actions.fail_campaign_send(db, msg.action_id, msg.error or "unknown")
        emit("delivery_failed", tenant_id=msg.tenant_id, ref=msg.id, channel=msg.channel, error=error)
        audit.record(db, msg.tenant_id, "delivery_failed", "Message could not be delivered", status="escalated",
                     patient_id=msg.patient_id, action_id=msg.action_id)
    return True


def _marketing_stopped(db: Session, msg: Message) -> None:
    """Meta refused a marketing message because the person stopped them in WhatsApp. Only marketing is blocked."""
    if demo_mode(get_tenant(db, msg.tenant_id))["enabled"]:
        return  # it went to the demo phone, not to this patient
    if patients.stop_whatsapp_offers(db, msg.patient_id, "wa_setting"):
        audit.record(db, msg.tenant_id, "reply_received", "turned marketing messages off in WhatsApp",
                     status="replied", actor_type="patient", patient_id=msg.patient_id)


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
    msg = db.scalar(select(Message).where(Message.provider_message_id == provider_message_id.split(".")[0]))  # SendGrid adds the recipient after a dot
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
