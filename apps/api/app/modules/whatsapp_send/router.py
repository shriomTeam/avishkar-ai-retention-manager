"""Platform admin: the keys for Meta's WhatsApp API, and which provider each clinic uses. Not for clinic staff.

A key goes in and never comes out: the page only learns whether one is saved.
"""

import logging
import uuid
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import current_admin
from app.modules import audit, templates, tenancy
from app.modules.whatsapp_send import meta, service
from app.modules.whatsapp_send.base import SetupError

log = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/whatsapp", tags=["admin"])


class AppIn(BaseModel):
    app_id: str = Field(max_length=64)
    app_secret: str = Field(default="", max_length=200)  # empty: keep the saved one


class MetaIn(BaseModel):
    account_ref: str = Field(max_length=64)  # WhatsApp Business Account ID
    sender_ref: str = Field(max_length=64)  # phone number ID
    token: str = Field(default="", max_length=2000)  # empty: keep the saved one
    pin: str = Field(default="", pattern=r"^(\d{6})?$")  # given: register the number with it


class ProviderIn(BaseModel):
    provider: Literal["mock", "twilio", "meta"]


class TestIn(BaseModel):
    to: str = Field(max_length=32)


def _do(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except SetupError as exc:
        raise HTTPException(409, str(exc)) from None
    except IntegrityError:
        raise HTTPException(409, "This number is already used by another clinic") from None


def _clinic(db: Session, clinic_id: uuid.UUID) -> tenancy.Tenant:
    try:
        return tenancy.get_tenant(db, clinic_id)
    except LookupError:
        raise HTTPException(404, "Clinic not found") from None


def _webhook_url() -> tuple[str, bool]:
    url = service.webhook_url()
    return url, url.startswith("https://") and "localhost" not in url


def _row(db: Session, t: tenancy.Tenant) -> dict:
    (provider, a), n = service.choice(db, t.id), templates.whatsapp_counts(db, t)
    ends = a.token_expires_at if a else None
    return {
        "id": str(t.id), "name": t.name, "provider": provider, "number": t.whatsapp_from_number,
        "meta": {"account_ref": a.waba_id, "sender_ref": a.phone_number_id, "number": service.number_of(a), "verified_name": a.verified_name,
                 "quality": a.quality, "token_saved": bool(a.token_enc), "token_expires_at": ends.isoformat() if ends else None,
                 "token_ends_soon": meta.expired(ends, timedelta(days=7)), "connected_by": a.connected_by} if a else None,
        "problem": service.problem(db, t), "messages_ready": n["ready"], "messages_waiting": n["waiting"],
    }


def _app(db: Session) -> dict | None:
    if service.on_server():  # an admin cannot change these here, and does not see the verify token
        return {"app_id": service.meta_keys(db)[0], "name": "", "on_server": True, "secret_saved": True, "verify_token": None,
                "updated_by": "", "updated_at": None}
    row = service.meta_app(db)
    if row is None:
        return None
    _, secret, verify = service.meta_keys(db)
    return {"app_id": row.app_id, "name": row.name, "on_server": False, "secret_saved": bool(secret), "verify_token": verify,
            "updated_by": row.updated_by, "updated_at": row.updated_at.isoformat()}


@router.get("")
def overview(admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    url, public = _webhook_url()
    return {
        "app": _app(db), "webhook_url": url, "webhook_public": public, "webhook_fields": meta.WEBHOOK_FIELDS, "api_version": get_settings().meta_graph_version,
        "scopes": meta.SCOPES, "clinics": [_row(db, t) for t in sorted(tenancy.list_tenants(db), key=lambda t: t.name.lower())],
    }


@router.put("/app")
def save_app(body: AppIn, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    _do(service.save_meta_app, db, body.app_id, body.app_secret, admin)
    log.info("the Meta app was changed by a platform admin")
    return _app(db)


def _log(db: Session, t: tenancy.Tenant, admin: str, what: str) -> None:
    audit.record(db, t.id, "settings_changed", f"Avishkar {what}", actor_type="user", actor_id=f"platform admin {admin}",
                 meta={"fields": ["whatsapp_provider"]})


@router.put("/clinics/{clinic_id}/meta")
def connect(clinic_id: uuid.UUID, body: MetaIn, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    """Try a clinic's keys at Meta and save them. The clinic sends through Meta from then on."""
    t = _clinic(db, clinic_id)
    _do(service.connect_meta, db, t, account_ref=body.account_ref, sender_ref=body.sender_ref, token=body.token, by=admin, pin=body.pin)
    templates.add_whatsapp(db, t)
    _log(db, t, admin, f"connected WhatsApp through Meta ({t.whatsapp_from_number})")
    return _row(db, t)


@router.put("/clinics/{clinic_id}/provider")
def switch(clinic_id: uuid.UUID, body: ProviderIn, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    """Move a clinic to another provider. Its messages are sent to Meta for approval again, for the new account."""
    t = _clinic(db, clinic_id)
    _do(service.use_provider, db, t, body.provider, admin)
    if t.whatsapp_from_number:
        templates.add_whatsapp(db, t)
    _log(db, t, admin, f"changed the WhatsApp provider to {body.provider}")
    return _row(db, t)


@router.delete("/clinics/{clinic_id}")
def forget(clinic_id: uuid.UUID, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    """Delete the clinic's saved keys. It goes back to the server's default provider."""
    t = _clinic(db, clinic_id)
    if service.forget(db, t, f"platform admin {admin}"):
        _log(db, t, admin, "removed the clinic's WhatsApp keys")
    return _row(db, t)


@router.post("/clinics/{clinic_id}/test")
def test(clinic_id: uuid.UUID, body: TestIn, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    """Send one message Meta approved to a phone the admin types, to see that the keys work."""
    t = _clinic(db, clinic_id)
    gw = service.gateway(db, t)
    if gw.name != "meta":
        raise HTTPException(409, "This clinic does not send through Meta")
    try:
        to = tenancy.normalize_sms_number(body.to)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    if not to:
        raise HTTPException(400, "Enter the phone number to send the test message to")
    sent = _do(gw.send_test, to)
    _log(db, t, admin, f"sent a WhatsApp test message to ***{to[-4:]}")
    return {"sent_to": to, "message": sent}
