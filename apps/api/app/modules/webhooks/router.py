"""Public webhooks. Every call is signature-checked before any data is read."""

import hmac
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.events import emit
from app.modules import actions, connectors, outreach, sync, templates, whatsapp_send
from app.modules.whatsapp_send import meta

log = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

MAX_WEBHOOK_BYTES = 2 * 1024 * 1024
TWIML_EMPTY = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
TWILIO_STATUS = {"queued": "queued", "sent": "sent", "delivered": "delivered", "undelivered": "failed", "failed": "failed",
                 "read": "delivered"}  # WhatsApp tells when a message was read


def _verify_twilio(request: Request, form: dict) -> None:
    s = get_settings()
    if "twilio" not in (s.sms_provider, s.whatsapp_provider):
        if s.env != "local":
            raise HTTPException(503, "Twilio is not configured")
        return  # local mock mode: unsigned test calls are allowed
    from twilio.request_validator import RequestValidator

    url = f"{s.public_base_url}{request.url.path}"
    if not RequestValidator(s.twilio_auth_token).validate(url, form, request.headers.get("x-twilio-signature", "")):
        emit("webhook_rejected", severity="WARNING", channel="sms")
        raise HTTPException(403, "Bad signature")


@router.post("/twilio/sms")
async def twilio_inbound(request: Request, db: Session = Depends(get_db)):
    """A patient's text or WhatsApp message. Twilio marks WhatsApp numbers with "whatsapp:" in front."""
    form = dict((await request.form()).items())
    _verify_twilio(request, form)
    to, sender, wa = form.get("To", ""), form.get("From", ""), "whatsapp:"
    record = outreach.record_inbound_whatsapp if to.startswith(wa) else outreach.record_inbound_sms
    result = record(db, to.removeprefix(wa), sender.removeprefix(wa), form.get("Body", ""), form.get("MessageSid", ""))
    log.info("twilio inbound: %s", result)
    return Response(TWIML_EMPTY, media_type="application/xml")


@router.post("/twilio/status")
async def twilio_status(request: Request, db: Session = Depends(get_db)):
    form = dict((await request.form()).items())
    _verify_twilio(request, form)
    status = TWILIO_STATUS.get(form.get("MessageStatus", ""))
    if status:
        outreach.update_delivery(db, form.get("MessageSid", ""), status, form.get("ErrorCode"))
    return Response(status_code=204)


@router.post("/sendgrid/events")
async def sendgrid_events(request: Request, db: Session = Depends(get_db)):
    s = get_settings()
    raw = await request.body()
    if s.sendgrid_webhook_public_key:
        from sendgrid.helpers.eventwebhook import EventWebhook

        ew = EventWebhook()
        key = ew.convert_public_key_to_ecdsa(s.sendgrid_webhook_public_key)
        ok = ew.verify_signature(
            raw.decode(), request.headers.get("x-twilio-email-event-webhook-signature", ""),
            request.headers.get("x-twilio-email-event-webhook-timestamp", ""), key)
        if not ok:
            emit("webhook_rejected", severity="WARNING", channel="email")
            raise HTTPException(403, "Bad signature")
    elif s.env != "local":
        raise HTTPException(503, "SendGrid webhook key is not configured")
    try:
        events = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid JSON") from None
    for e in events if isinstance(events, list) else []:
        mid, kind = e.get("sg_message_id", "").split(".")[0], e.get("event")  # what follows the dot names the recipient, not the message
        if kind == "delivered":
            outreach.update_delivery(db, mid, "delivered")
        elif kind in ("bounce", "dropped"):
            outreach.update_delivery(db, mid, "failed", e.get("reason", "")[:100])
        elif kind in ("unsubscribe", "spamreport"):
            outreach.record_email_unsubscribe(db, mid)
    return Response(status_code=204)


@router.get("/meta/whatsapp")
def meta_hello(request: Request, db: Session = Depends(get_db)):
    """Meta checks the address once, when an admin enters it there with our verify token."""
    q, verify = request.query_params, whatsapp_send.meta_keys(db)[2]
    if not verify or q.get("hub.mode") != "subscribe" or not hmac.compare_digest(q.get("hub.verify_token", "").encode(), verify.encode()):
        raise HTTPException(403, "Bad verify token")
    return PlainTextResponse(q.get("hub.challenge", ""))


@router.post("/meta/whatsapp")
async def meta_whatsapp(request: Request, db: Session = Depends(get_db)):
    """Everything Meta tells us about the clinics' WhatsApp numbers. Meta repeats a call we do not answer with 200, so
    each event is safe to handle twice."""
    raw = await request.body()
    if len(raw) > 2 * MAX_WEBHOOK_BYTES:  # Meta sends up to 3 MB
        raise HTTPException(413)
    if not meta.signed(raw, request.headers.get("x-hub-signature-256"), whatsapp_send.meta_keys(db)[1]):
        emit("webhook_rejected", severity="WARNING", channel="whatsapp")
        raise HTTPException(403, "Bad signature")
    try:
        found = meta.events(json.loads(raw))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(400, "Unexpected format") from None
    again: list = []
    for e in found:
        if e.kind == "wording":
            again += templates.whatsapp_event(db, f"meta:{e.account_ref}", e.ref, e.status, e.detail)
        elif e.kind == "account":
            lost = e.status == "lost"
            for tenant_id in whatsapp_send.mark_account(db, e.account_ref, (f"Meta disconnected this number{f' ({e.detail})' if e.detail else ''}") if lost else None):
                emit("whatsapp_disconnected" if lost else "whatsapp_reconnected", severity="WARNING", tenant_id=tenant_id)
        else:
            log.info("meta whatsapp %s: %s", e.kind, outreach.record_whatsapp_event(db, e, "meta"))
    db.commit()
    if again:
        actions.request_analysis(list(dict.fromkeys(again)), again=True)
    return Response(status_code=200)


@router.post("/pms/{token}")
async def pms_event(token: str, request: Request, db: Session = Depends(get_db)):
    """Webhook pipe for every platform (Zenoti, later Mangomint, Boulevard, ...).

    The random token in the URL picks the clinic's connection; the platform's receiver checks a signature too
    when the clinic gave us the signing secret. Duplicates are answered 200 and ignored.
    """
    conn = connectors.find_by_webhook_token(db, token)
    if conn is None:
        raise HTTPException(404)
    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413)
    try:
        result = sync.ingest_webhook(db, conn, dict(request.headers), raw)
    except connectors.WebhookAuthError:
        emit("webhook_rejected", severity="WARNING", tenant_id=conn.tenant_id, ref=conn.id)
        raise HTTPException(401, "Bad signature") from None
    log.info("pms webhook %s for connection %s: %s", conn.provider, conn.id, result.get("status"))
    return {"ok": True, "status": result["status"]}
