"""Public webhooks. Every call is signature-checked before any data is read."""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.events import emit
from app.modules import connectors, outreach, reports, sync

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
    if result["status"] == "processed":
        reports.attribute_outcomes(db, conn.tenant_id, result["patient_ids"])  # only those the event changed
    log.info("pms webhook %s for connection %s: %s", conn.provider, conn.id, result.get("status"))
    return {"ok": True, "status": result["status"]}
