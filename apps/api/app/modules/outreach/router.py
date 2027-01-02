"""Channel setup for the Connections page: SMS (Twilio number), WhatsApp (sender) and email (sender)."""

import logging
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import ProviderError
from app.core.security import Principal, current_principal, require
from app.modules import actions, ai_agent, audit, patients, rules, templates, whatsapp_send
from app.modules.outreach import conversations, email_config, numbers, status, unsubscribe
from app.modules.outreach.service import (
    AUTO_REPLIES_PER_DAY,
    QUIET_END,
    QUIET_START,
    auto_reply_enabled,
    send_test_email,
    send_test_sms,
    sms_footer,
)
from app.modules.tenancy import (
    demo_mode,
    get_tenant,
    get_tenant_by_sms_number,
    get_tenant_by_whatsapp_number,
    is_sender_name,
    merge_settings,
    normalize_sms_number,
    quiet_hours_off,
    sending_paused,
    set_sending_paused,
    set_sms_number,
    set_whatsapp_number,
    tenant_setting,
    whatsapp_covered_by_sms,
)

log = logging.getLogger(__name__)
router = APIRouter(tags=["channels"])
public_router = APIRouter(tags=["unsubscribe"])  # no session: the patient opens it from an email


@public_router.get("/unsubscribe/{token}")
def unsubscribe_info(token: str, db: Session = Depends(get_db)):
    """What the confirm page shows. Opening the link never unsubscribes anyone: mail scanners open every link."""
    info = unsubscribe.describe(db, token)
    if info is None:
        raise HTTPException(404, "This link is not valid")
    return info


@public_router.post("/unsubscribe/{token}")
def unsubscribe_confirm(token: str, db: Session = Depends(get_db)):
    """The patient pressed the button, or their mail app sent the one-click POST (List-Unsubscribe-Post)."""
    info = unsubscribe.confirm(db, token)
    if info is None:
        raise HTTPException(404, "This link is not valid")
    db.commit()
    return {"ok": True, **info}


router.include_router(conversations.router)


def _twilio_call(fn, *args):
    try:
        return fn(*args)
    except numbers.TwilioUnavailable as exc:
        raise HTTPException(409, str(exc)) from None
    except numbers.NumberError as exc:
        raise HTTPException(400, str(exc)) from None


# ---------------- how sending works ----------------

@router.get("/sending-rules")
def sending_rules(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """The numbers behind every check a message passes, for the "How sending works" page. Read only, any team member.

    Taken from the same constants and settings the send code uses, so the page cannot drift from the real rules.
    """
    t = get_tenant(db, p.tenant_id)
    demo = demo_mode(t)
    return {
        "clinic": t.name, "timezone": t.timezone,
        "quiet_hours": {"start": QUIET_START, "end": QUIET_END, "off": quiet_hours_off(t)},
        "paused": sending_paused(t),
        "weekly_limit": int(tenant_setting(t, "max_messages_per_patient_per_7d")),
        "positive_daily_cap": rules.POSITIVE_DAILY_CAP,
        "cooldown_days": get_settings().action_cooldown_days,
        "today_size": int(tenant_setting(t, "today_digest_size")), "retry_days": actions.RETRY_AFTER_DAYS,
        "demo": {"enabled": demo["enabled"], "has_phone": bool(demo["phone"]), "has_email": bool(demo["email"])},
        "auto_reply": auto_reply_enabled(t), "auto_reply_available": ai_agent.patient_data_allowed(),
        "auto_replies_per_day": AUTO_REPLIES_PER_DAY,
        "sms_footer": sms_footer(t).strip(),
        "email_ready": status.email_setup_problem(t) is None,
        "whatsapp": bool(t.whatsapp_from_number),
        "has_review_link": bool(tenant_setting(t, "review_url")),
        "has_booking_link": bool(tenant_setting(t, "booking_url")),
    }


# ---------------- pause all messages ----------------
# Anyone who may send may stop sending at once. Starting again is a settings decision.

@router.post("/sending/pause")
def pause_sending(p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    set_sending_paused(db, get_tenant(db, p.tenant_id), True)
    held = actions.hold_approved(db, p.tenant_id)
    audit.record(db, p.tenant_id, "settings_changed", f"{p.email} paused all messages ({held} waiting messages held)",
                 actor_type="user", actor_id=p.email)
    return {"paused": True, "held": held}


@router.post("/sending/resume")
def resume_sending(p: Principal = Depends(require(perm.SETTINGS_MANAGE)), db: Session = Depends(get_db)):
    set_sending_paused(db, get_tenant(db, p.tenant_id), False)
    audit.record(db, p.tenant_id, "settings_changed", f"{p.email} turned messages on again", actor_type="user", actor_id=p.email)
    return {"paused": False}


# ---------------- SMS (Twilio) ----------------

class UseNumber(BaseModel):
    sid: str = Field(pattern=r"^PN[0-9a-f]{32}$")


class BuyNumber(BaseModel):
    phone_number: str = Field(pattern=r"^\+1\d{10}$")
    confirm_monthly_charge: bool = False
    replace: bool = False  # the clinic already has a number: buying another costs more money


@router.get("/sms")
def sms_status(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    live = numbers.enabled()
    return {
        "mode": "twilio" if live else "mock",
        "number": tenant.sms_from_number,
        "account": numbers.account_info() if live else None,
        # False means the saved number is not in the Twilio account, so every message would fail.
        "number_in_account": numbers.owns_number(tenant.sms_from_number) if live and tenant.sms_from_number and not is_sender_name(tenant.sms_from_number) else None,
        "number_releasable": numbers.can_release(tenant.sms_from_number) if live and tenant.sms_from_number else None,
        "messaging_service": bool(get_settings().twilio_messaging_service_sid),
        "auto_reply": auto_reply_enabled(tenant),
        "auto_reply_available": ai_agent.patient_data_allowed(),
        "test_number": (tenant.settings or {}).get("sms_test_number"),  # last number used for a test text
    }


@router.get("/sms/numbers")
def sms_numbers(p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    """Numbers the clinic may take: free ones meant for clinics."""
    free = []
    for n in _twilio_call(numbers.list_pool_numbers):
        owner = get_tenant_by_sms_number(db, n["number"])
        if owner is None:
            free.append(n)
    return {"numbers": free}


@router.get("/sms/available")
def sms_available(area_code: str, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE))):
    found = _twilio_call(numbers.search_available, area_code)
    return {"numbers": found, "monthly_price": _twilio_call(numbers.monthly_price)}


@router.post("/sms/use")
def sms_use(body: UseNumber, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    pool = {n["sid"]: n["number"] for n in _twilio_call(numbers.list_pool_numbers)}
    if body.sid not in pool:
        raise HTTPException(400, "That number is not available for clinics")
    try:
        set_sms_number(db, tenant, pool[body.sid])  # checks that no other clinic has it
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    result = _twilio_call(numbers.take_pool_number, body.sid, tenant.name)
    audit.record(db, p.tenant_id, "sms_number_set", f"{p.email} set the SMS number to {result['number']}",
                 actor_type="user", actor_id=p.email)
    return result


@router.post("/sms/buy", status_code=201)
def sms_buy(body: BuyNumber, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    """Buy a new Twilio number. Costs money every month, so two guards: explicit confirmation, and no second number by accident."""
    if not body.confirm_monthly_charge:
        raise HTTPException(400, "Confirm that Twilio will charge a monthly fee for this number")
    tenant = get_tenant(db, p.tenant_id)
    if tenant.sms_from_number and not body.replace:
        raise HTTPException(409, "This clinic already has a number. Confirm that you want to buy another one.")
    result = _twilio_call(numbers.buy_number, body.phone_number, tenant.name)
    audit.record(db, p.tenant_id, "sms_number_bought", f"{p.email} bought the number {result['number']} (monthly charge)",
                 status="sent", actor_type="user", actor_id=p.email)
    try:
        set_sms_number(db, tenant, result["number"])
    except ValueError:  # cannot happen for a new number. If it does, the money is spent: say so clearly.
        log.error("bought number %s but could not save it", result["number"])
        raise HTTPException(500, f"The number {result['number']} was bought but could not be saved. Contact support.") from None
    return result


class AutoReplyBody(BaseModel):
    enabled: bool


@router.put("/sms/auto-reply")
def sms_auto_reply(body: AutoReplyBody, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    """Turn the AI auto-reply on or off for this clinic. Off is the default."""
    if body.enabled and not ai_agent.patient_data_allowed():
        raise HTTPException(409, "Automatic replies are not available: patient messages are never sent to an AI")
    tenant = get_tenant(db, p.tenant_id)
    if merge_settings(db, tenant, {"sms_auto_reply": body.enabled}):
        audit.record(db, p.tenant_id, "settings_changed",
                     f"{p.email} turned SMS auto-reply {'on' if body.enabled else 'off'}",
                     actor_type="user", actor_id=p.email, meta={"fields": ["sms_auto_reply"]})
    return {"auto_reply": auto_reply_enabled(tenant)}


class ReleaseBody(BaseModel):
    confirm_release: bool = False


@router.post("/sms/release")
def sms_release(body: ReleaseBody, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    """Give the clinic's number back to Twilio. It cannot be undone, so it needs an explicit confirmation."""
    if not body.confirm_release:
        raise HTTPException(400, "Confirm that the number will be given back to Twilio and cannot be recovered")
    tenant = get_tenant(db, p.tenant_id)
    number = tenant.sms_from_number
    if not number:
        raise HTTPException(409, "This clinic has no sending number")
    _twilio_call(numbers.release_number, number)
    set_sms_number(db, tenant, None)
    audit.record(db, p.tenant_id, "sms_number_released", f"{p.email} released the number {number} to Twilio",
                 actor_type="user", actor_id=p.email)
    return {"released": number}


class TestSms(BaseModel):
    to: str | None = None  # empty: use the saved test number


@router.post("/sms/test")
def sms_test(body: TestSms, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    """Send one sample text to a phone number the owner types (or the saved one). The number is then saved as the default."""
    tenant = get_tenant(db, p.tenant_id)
    if not tenant.sms_from_number:
        raise HTTPException(409, "Set a sending number first")
    try:
        to = normalize_sms_number(body.to) or (tenant.settings or {}).get("sms_test_number")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    if not to:
        raise HTTPException(400, "Enter the phone number to send the test text to")
    try:
        provider = send_test_sms(tenant, to)
    except ProviderError as exc:  # for example a trial account, a number Twilio rejects, or a bad sender number
        log.warning("test sms failed: %s", exc)
        raise HTTPException(502, f"The text was not sent ({exc}). Check the number, and your Twilio account.") from None
    merge_settings(db, tenant, {"sms_test_number": to})
    audit.record(db, p.tenant_id, "sms_test_sent", f"{p.email} sent a test text to ***{to[-4:]}", actor_type="user", actor_id=p.email)
    return {"sent_to": to, "provider": provider}


# ---------------- WhatsApp ----------------

class WhatsAppBody(BaseModel):
    number: str | None = Field(None, max_length=32)  # empty: disconnect
    covered_by_sms: bool = False  # the owner confirms that text consent covers WhatsApp


def _whatsapp_out(db: Session, tenant) -> dict:
    gw, n, number = whatsapp_send.gateway(db, tenant), templates.whatsapp_counts(db, tenant), tenant.whatsapp_from_number
    return {
        "mode": gw.name if gw.live else "mock", "number": number,
        # Set by an Avishkar admin (Meta): the clinic switches it on and off, but cannot enter another number.
        "managed_number": whatsapp_send.managed_number(db, tenant), "needs_admin": whatsapp_send.problem(db, tenant) is not None,
        # False means the provider does not know this WhatsApp sender, so every message would fail. None: we cannot tell.
        "number_in_account": gw.knows_number(number) if gw.live and number else None,
        "covered_by_sms": whatsapp_covered_by_sms(tenant),
        # A clinic in France: consent to texts covers nothing, each patient has to agree to WhatsApp.
        "own_consent_only": actions.whatsapp_needs_own_consent(tenant), "webhook_url": numbers.inbound_webhook_url() if gw.name != "meta" else None,
        "messages_ready": n["ready"], "messages_waiting": n["waiting"],
    }


@router.get("/whatsapp")
def whatsapp_status(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return _whatsapp_out(db, get_tenant(db, p.tenant_id))


@router.put("/whatsapp")
def whatsapp_save(body: WhatsAppBody, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    """Connect the clinic's WhatsApp sender, change what consent covers, or disconnect."""
    tenant = get_tenant(db, p.tenant_id)
    try:
        number = normalize_sms_number(body.number)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    before, managed = tenant.whatsapp_from_number, whatsapp_send.managed_number(db, tenant)
    if number and managed and number != managed:
        raise HTTPException(409, "Your WhatsApp number is set by Avishkar. Ask your Avishkar administrator to change it.")
    if number and number != before:
        if get_tenant_by_whatsapp_number(db, number):
            raise HTTPException(409, "This number is already used by another clinic")
        gw = whatsapp_send.gateway(db, tenant)
        if gw.live and gw.knows_number(number) is False:
            raise HTTPException(400, "This number is not a WhatsApp sender in the Twilio account yet. Register it there first.")
    set_whatsapp_number(db, tenant, number)
    if number != before:
        audit.record(db, p.tenant_id, "settings_changed",
                     f"{p.email} connected WhatsApp ({number})" if number else f"{p.email} disconnected WhatsApp",
                     actor_type="user", actor_id=p.email, meta={"fields": ["whatsapp_from_number"]})
    if body.covered_by_sms != whatsapp_covered_by_sms(tenant):
        merge_settings(db, tenant, {"whatsapp_covered_by_sms": body.covered_by_sms})
        audit.record(db, p.tenant_id, "settings_changed",
                     f"{p.email} confirmed that text consent covers WhatsApp" if body.covered_by_sms
                     else f"{p.email} took back that text consent covers WhatsApp",
                     actor_type="user", actor_id=p.email, meta={"fields": ["whatsapp_covered_by_sms"]})
    if number and not before:
        templates.add_whatsapp(db, tenant)  # messages Meta approved before the sender was connected
    return _whatsapp_out(db, tenant)


# ---------------- Email (SendGrid) ----------------

class EmailBody(BaseModel):
    from_name: str = Field(min_length=1, max_length=100)
    from_email: EmailStr
    postal_address: str = Field(min_length=10, max_length=300)


def _email_out(tenant) -> dict:
    es = email_config.email_settings(tenant)
    check = email_config.check_from_address(es["from_email"])
    live = email_config.live()
    return {
        "mode": "sendgrid" if live else "mock", **es,
        "from_check": check,
        "ready": (not live) or (check["ok"] is not False and bool(es["postal_address"])),
        "domains": email_config.verified_domains() if live else None,
    }


@router.get("/email")
def email_status(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return _email_out(get_tenant(db, p.tenant_id))


@router.put("/email")
def email_save(body: EmailBody, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    check = email_config.check_from_address(body.from_email)
    if check["ok"] is False:
        raise HTTPException(400, check["reason"])
    changed = merge_settings(db, tenant, {
        "email_from_name": body.from_name.strip(), "email_from_address": body.from_email.strip(),
        "email_postal_address": body.postal_address.strip(),
    })
    if changed:
        audit.record(db, p.tenant_id, "settings_changed", f"{p.email} changed the email sender",
                     actor_type="user", actor_id=p.email, meta={"fields": changed})
    return _email_out(tenant)


@router.post("/email/test")
def email_test(p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    """Send one sample email to the signed-in owner (only to their own address)."""
    tenant = get_tenant(db, p.tenant_id)
    try:
        provider = send_test_email(tenant, p.email)
    except Exception as exc:  # provider errors: show a short reason, log the detail
        log.warning("test email failed: %s", type(exc).__name__)
        raise HTTPException(502, "The email provider rejected the test email. Check the from address and the SendGrid key.") from None
    return {"sent_to": p.email, "provider": provider}


# ---------------- do not contact ----------------

class SuppressBody(BaseModel):
    reason: Literal["clinic_flag", "erasure"] = "clinic_flag"


def _patient(db: Session, p: Principal, patient_id: uuid.UUID):
    patient = patients.get_patient(db, p.tenant_id, patient_id)
    if patient is None:
        raise HTTPException(404, "Patient not found")
    return patient


@router.post("/patients/{patient_id}/suppression")
def suppress_patient(patient_id: uuid.UUID, body: SuppressBody, p: Principal = Depends(require(perm.DNC_SET)),
                     db: Session = Depends(get_db)):
    """Do not contact this patient. Works at once: open cards are taken back and approved messages are not sent."""
    patient = _patient(db, p, patient_id)
    if patients.suppression(db, patient.id) not in (body.reason, "erasure"):
        patients.suppress(db, patient, body.reason, p.email)
        audit.record(db, p.tenant_id, "do_not_contact", "marked as do not contact", actor_type="user",
                     actor_id=p.email, patient_id=patient.id, meta={"reason": body.reason})
    return {"reason": patients.suppression(db, patient.id), "cards_withdrawn": actions.withdraw_open(db, p.tenant_id, patient.id)}


@router.delete("/patients/{patient_id}/suppression")
def lift_suppression(patient_id: uuid.UUID, p: Principal = Depends(require(perm.DNC_LIFT)), db: Session = Depends(get_db)):
    """The clinic may contact this patient again. A mark for erasure stays."""
    patient = _patient(db, p, patient_id)
    if patients.lift_suppression(db, patient):
        audit.record(db, p.tenant_id, "do_not_contact", "may be contacted again", actor_type="user",
                     actor_id=p.email, patient_id=patient.id)
    return {"reason": patients.suppression(db, patient.id)}


class OptOutBody(BaseModel):
    channel: Literal["sms", "email", "whatsapp"]


@router.get("/patients/{patient_id}/consent")
def consent(patient_id: uuid.UUID, p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    """What this patient allows, and how that came to be."""
    patient, tenant = _patient(db, p, patient_id), get_tenant(db, p.tenant_id)

    whatsapp_ok = actions.whatsapp_block(patient, tenant) != "no_whatsapp_consent"

    def state(channel: str, address: str | None, allowed: bool, out_at) -> dict:
        stopped = out_at or getattr(patients.opted_out(db, p.tenant_id, channel, address), "created_at", None)
        return {"address": bool(address), "allowed": allowed and not stopped, "opted_out_at": stopped}

    return {
        "name": patient.full_name,
        "sms": state("sms", patient.phone, patient.sms_opt_in, patient.sms_opted_out_at),
        "email": state("email", patient.email, patient.email_opt_in, patient.email_opted_out_at),
        # None: the clinic does not use WhatsApp. `basis`: the patient's own yes, or texts (their consent to texts covers it).
        "whatsapp": state("whatsapp", patient.phone, whatsapp_ok, patient.whatsapp_opted_out_at)
        | {"basis": None if not whatsapp_ok else "own" if patient.whatsapp_opt_in else "texts",
           "refused": patient.whatsapp_opt_in is False,
           "offers_stopped_at": patients.whatsapp_offers_stopped(db, patient)} if tenant.whatsapp_from_number else None,
        "do_not_contact": patients.suppression(db, patient.id),
        "history": [{"at": e.created_at, "channel": e.channel, "granted": e.granted, "source": e.source, "by": e.actor}
                    for e in patients.consent_history(db, p.tenant_id, patient.id)],
    }


@router.post("/patients/{patient_id}/opt-out")
def opt_out_patient(patient_id: uuid.UUID, body: OptOutBody, p: Principal = Depends(require(perm.DNC_SET)),
                    db: Session = Depends(get_db)):
    """The patient told the clinic to stop. Staff can record it; only the patient can undo it."""
    patient = _patient(db, p, patient_id)
    if body.channel == "whatsapp":
        patients.mark_whatsapp(db, patient.id, opted_in=False, source="staff")
    else:
        mark = patients.mark_sms_opted_out if body.channel == "sms" else patients.mark_email_opted_out
        mark(db, patient.id, source="staff")
    audit.record(db, p.tenant_id, "unsubscribed", f"{p.email} recorded that {patient.full_name} wants no more {body.channel}",
                 actor_type="user", actor_id=str(p.user_id), patient_id=patient.id)
    return {"ok": True}


class WhatsAppOptInBody(BaseModel):
    how: Literal["in_person", "form", "phone", "online"]  # where the patient said yes


@router.post("/patients/{patient_id}/whatsapp-offers")
def allow_whatsapp_offers(patient_id: uuid.UUID, body: WhatsAppOptInBody, p: Principal = Depends(require(perm.MESSAGES_SEND)),
                          db: Session = Depends(get_db)):
    """The patient asks for offers again after switching them off in WhatsApp. It never undoes a STOP."""
    patient, tenant = _patient(db, p, patient_id), get_tenant(db, p.tenant_id)
    if patient.whatsapp_opted_out_at is not None or patients.opted_out(db, p.tenant_id, "whatsapp", patient.phone):
        raise HTTPException(409, "This patient stopped WhatsApp messages. Only they can turn them on again, by sending START there")
    if patients.allow_whatsapp_offers(db, patient, f"staff_{body.how}"):
        audit.record(db, p.tenant_id, "whatsapp_opt_in", f"{p.email} recorded that the patient asked for WhatsApp offers again",
                     actor_type="user", actor_id=str(p.user_id), patient_id=patient.id, meta={"how": body.how})
        templates.add_whatsapp(db, tenant)  # waiting cards may offer it again
    return {"ok": True}


@router.post("/patients/{patient_id}/whatsapp-opt-in")
def whatsapp_opt_in(patient_id: uuid.UUID, body: WhatsAppOptInBody, p: Principal = Depends(require(perm.MESSAGES_SEND)),
                    db: Session = Depends(get_db)):
    """The patient agreed to WhatsApp messages and staff write it down: who, when and how is kept. It never undoes a STOP."""
    patient = _patient(db, p, patient_id)
    if patient.anonymised_at is not None:
        raise HTTPException(409, "This patient is anonymised")
    if not patient.phone:
        raise HTTPException(409, "This patient has no mobile number")
    if not patients.record_whatsapp_consent(db, patient, f"staff_{body.how}"):
        raise HTTPException(409, "This patient stopped WhatsApp messages. Only they can turn them on again, by sending START there")
    audit.record(db, p.tenant_id, "whatsapp_opt_in", f"{p.email} recorded that the patient agreed to WhatsApp messages",
                 actor_type="user", actor_id=str(p.user_id), patient_id=patient.id, meta={"how": body.how})
    return {"ok": True}
