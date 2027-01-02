import hmac
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.events import emit
from app.core.security import Principal, current_principal, require
from app.modules import actions, outreach, templates, whatsapp_send
from app.modules.tenancy import get_tenant
from app.modules.whatsapp_connect import meta, service

log = logging.getLogger(__name__)
router = APIRouter(prefix="/whatsapp/connect", tags=["whatsapp"])
webhook_router = APIRouter(prefix="/webhooks/whatsapp", tags=["webhooks"])

MAX_WEBHOOK_BYTES = 4 * 1024 * 1024  # Meta sends up to 3 MB
ID = r"^[A-Za-z0-9_-]{1,40}$"


class ConnectBody(BaseModel):
    code: str = Field(min_length=1, max_length=2048)
    waba_id: str = Field(pattern=ID)
    phone_number_id: str | None = Field(default=None, pattern=ID)  # may be left out for a number on the Business app
    coexistence: bool = False

    @model_validator(mode="after")
    def _number_given(self):
        if self.phone_number_id is None and not self.coexistence:
            raise ValueError("phone_number_id is needed")
        return self


class RetryBody(BaseModel):
    pin: str | None = Field(default=None, pattern=r"^\d{6}$")
    move: bool = False  # take the number over from the other site


def _run(fn):
    try:
        return fn()
    except service.ConnectError as e:
        raise HTTPException(e.status, e.message) from None


def _send_from_it(db: Session, p: Principal, a, *, retried: bool = False):
    """Once connected, the clinic sends from this number, and cards offer WhatsApp when Meta has approved a message."""
    if a.status == "connected":
        tenant = get_tenant(db, p.tenant_id)
        try:
            if whatsapp_send.use_connected(db, tenant, p.email, retried=retried):
                templates.add_whatsapp(db, tenant)
        except whatsapp_send.SetupError:  # another clinic sends from this number through another provider
            raise HTTPException(409, service.IN_USE) from None
    return a


@router.get("/config")
def get_config(p: Principal = Depends(current_principal)):
    return service.config()


@router.get("")
def get_status(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return service.view(service.live(db, p.tenant_id))


@router.post("")
def connect(
    body: ConnectBody, p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)
):
    a = _run(
        lambda: service.connect(
            db, p.tenant_id, p.email, body.code, body.waba_id, body.phone_number_id, body.coexistence
        )
    )
    return service.view(_send_from_it(db, p, a))


@router.post("/retry")
def retry(body: RetryBody, p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)):
    a = _run(lambda: service.retry(db, p.tenant_id, p.email, body.pin, body.move))
    return service.view(_send_from_it(db, p, a, retried=True))


@router.post("/disconnect")
def disconnect(p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)):
    _run(lambda: whatsapp_send.disconnect(db, get_tenant(db, p.tenant_id), p.email))
    return service.view(None)


# ---------- Meta calls us. One URL for every clinic ----------
# The keys are the server's own (META_*), or the ones an admin saved on the WhatsApp page of the admin panel.


@webhook_router.get("/meta")
def verify(
    mode: str | None = Query(None, alias="hub.mode"),
    token: str | None = Query(None, alias="hub.verify_token"),
    challenge: str | None = Query(None, alias="hub.challenge"),
    db: Session = Depends(get_db),
):
    known = [meta.verify_token() if service.available() else "", whatsapp_send.meta_keys(db)[2]]
    if (
        mode != "subscribe"
        or not token
        or not any(want and hmac.compare_digest(token.encode(), want.encode()) for want in known)
    ):
        raise HTTPException(403, "Not allowed")
    return PlainTextResponse(challenge or "")


@webhook_router.post("/meta")
async def receive(request: Request, db: Session = Depends(get_db)):
    secret = whatsapp_send.meta_keys(db)[1]
    if not service.available() and not secret:
        raise HTTPException(503, "WhatsApp is not configured")
    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "Too large")
    signature = request.headers.get("x-hub-signature-256")
    if not (service.available() and meta.signature_ok(raw, signature)) and not whatsapp_send.signed(raw, signature, secret):
        emit("webhook_rejected", severity="WARNING", channel="whatsapp")
        raise HTTPException(403, "Bad signature")
    changed = service.handle_webhook(db, raw)
    if changed:
        log.info("whatsapp account events applied: %d", changed)  # a count only: never the body
    again = _apply(db, raw)
    db.commit()
    if again:
        actions.request_analysis(list(dict.fromkeys(again)), again=True)
    return Response(status_code=200)


def _apply(db: Session, raw: bytes) -> list:
    """Patients' messages, delivery receipts and Meta's answers about a wording. Meta repeats a call we do not answer
    with 200, so each event is safe to handle twice. Returns the cards to write again."""
    try:
        found = whatsapp_send.events(json.loads(raw))
    except (ValueError, AttributeError, TypeError):
        log.warning("a whatsapp webhook came in a form we do not know")  # the same call would fail again: no retry
        return []
    again: list = []
    for e in found:
        if e.kind == "wording":
            again += templates.whatsapp_event(db, f"meta:{e.account_ref}", e.ref, e.status, e.detail)
        else:
            log.info("whatsapp %s: %s", e.kind, outreach.record_whatsapp_event(db, e, "meta"))
    return again
