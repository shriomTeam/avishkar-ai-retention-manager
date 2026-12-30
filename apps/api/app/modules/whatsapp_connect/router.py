import hmac
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.events import emit
from app.core.security import Principal, current_principal, require
from app.modules.whatsapp_connect import meta, service

log = logging.getLogger(__name__)
router = APIRouter(prefix="/whatsapp/connect", tags=["whatsapp"])
webhook_router = APIRouter(prefix="/webhooks/whatsapp", tags=["webhooks"])

MAX_WEBHOOK_BYTES = 1024 * 1024
ID = r"^[A-Za-z0-9_-]{1,40}$"


class ConnectBody(BaseModel):
    code: str = Field(min_length=1, max_length=2048)
    waba_id: str = Field(pattern=ID)
    phone_number_id: str = Field(pattern=ID)
    coexistence: bool = False


class RetryBody(BaseModel):
    pin: str | None = Field(default=None, pattern=r"^\d{6}$")


def _run(fn):
    try:
        return fn()
    except service.ConnectError as e:
        raise HTTPException(e.status, e.message) from None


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
    return service.view(a)


@router.post("/retry")
def retry(body: RetryBody, p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)):
    return service.view(_run(lambda: service.retry(db, p.tenant_id, p.email, body.pin)))


@router.post("/disconnect")
def disconnect(p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)):
    _run(lambda: service.disconnect(db, p.tenant_id, p.email))
    return service.view(None)


# ---------- Meta calls us. One URL for every clinic ----------


@webhook_router.get("/meta")
def verify(
    mode: str | None = Query(None, alias="hub.mode"),
    token: str | None = Query(None, alias="hub.verify_token"),
    challenge: str | None = Query(None, alias="hub.challenge"),
):
    want = meta.verify_token()
    if (
        not service.available()
        or mode != "subscribe"
        or not want
        or not token
        or not hmac.compare_digest(token, want)
    ):
        raise HTTPException(403, "Not allowed")
    return PlainTextResponse(challenge or "")


@webhook_router.post("/meta")
async def receive(request: Request, db: Session = Depends(get_db)):
    if not service.available():
        raise HTTPException(503, "WhatsApp is not configured")
    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "Too large")
    if not meta.signature_ok(raw, request.headers.get("x-hub-signature-256")):
        emit("webhook_rejected", severity="WARNING", channel="whatsapp")
        raise HTTPException(403, "Bad signature")
    changed = service.handle_webhook(db, raw)
    if changed:
        log.info("whatsapp account events applied: %d", changed)  # a count only: never the body
    return Response(status_code=200)
