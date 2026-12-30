"""Unsubscribe links, for email and for texts sent from a sender name.

A link carries a signed token (clinic and patient), so it cannot be guessed or changed. Opening the link only shows a
page: mail scanners open every link, so a GET never unsubscribes anyone. The patient confirms with a button (POST).
Mail apps use the same POST for the one-click List-Unsubscribe header (RFC 8058).
"""

import base64
import hashlib
import hmac
import uuid

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules import audit, patients
from app.modules.tenancy import get_tenant

TEST_TOKEN = "test"  # the link in "send a test to me": it must never unsubscribe a real patient


def _key(channel: str) -> bytes:
    return hashlib.sha256(f"{channel}-unsubscribe:".encode() + get_settings().session_secret.encode()).digest()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _sign(body: str, channel: str) -> str:
    return _b64(hmac.new(_key(channel), body.encode(), hashlib.sha256).digest()[:16])


def make_token(tenant_id: uuid.UUID, patient_id: uuid.UUID, channel: str = "email") -> str:
    body = _b64(tenant_id.bytes + patient_id.bytes)
    return f"{body}.{_sign(body, channel)}"


def read_token(token: str) -> tuple[uuid.UUID, uuid.UUID, str] | None:
    try:
        body, sig = token.split(".")
        channel = next((c for c in ("email", "sms") if hmac.compare_digest(sig, _sign(body, c))), None)
        if channel is None:
            return None
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        return uuid.UUID(bytes=raw[:16]), uuid.UUID(bytes=raw[16:32]), channel
    except (ValueError, TypeError):
        return None


def links(token: str) -> dict[str, str]:
    """page: what the patient opens (asks first). post: the address a mail app POSTs to for one-click."""
    base = get_settings().web_base_url.rstrip("/")
    return {"page": f"{base}/unsubscribe/{token}", "post": f"{base}/api/unsubscribe/{token}"}


def describe(db: Session, token: str) -> dict | None:
    """What the confirm page shows. Changes nothing."""
    if token == TEST_TOKEN:
        return {"test": True, "clinic": ""}
    ids = read_token(token)
    if ids is None:
        return None
    tenant_id, patient_id, channel = ids
    try:
        tenant = get_tenant(db, tenant_id)
    except LookupError:
        return None
    p = patients.get_patient(db, tenant_id, patient_id)
    if p is None:
        return None
    out = p.sms_opted_out_at if channel == "sms" else p.email_opted_out_at
    return {"test": False, "clinic": tenant.name, "channel": channel, "already": out is not None}


def confirm(db: Session, token: str) -> dict | None:
    """The patient pressed the button (or their mail app sent the one-click POST). Safe to repeat."""
    info = describe(db, token)
    if info is None:
        return None
    if info["test"]:
        return info
    tenant_id, patient_id, channel = read_token(token)
    if not info["already"]:
        if channel == "sms":
            patients.mark_sms_opted_out(db, patient_id, "link")
        else:
            patients.mark_email_opted_out(db, patient_id)
        what = "texts" if channel == "sms" else "email"
        audit.record(db, tenant_id, "unsubscribed", f"Patient unsubscribed from {what} with the link in the message",
                     status="replied", actor_type="patient", patient_id=patient_id)
    return {**info, "already": True}
