"""Which WhatsApp provider a clinic uses, and the keys for it."""

import json
import logging
import re
import secrets
import uuid
from datetime import datetime, timezone

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decrypt_secret, encrypt_secret
from app.modules import tenancy
from app.modules.whatsapp_send import meta
from app.modules.whatsapp_send.base import Gateway, SetupError
from app.modules.whatsapp_send.meta import MetaGateway
from app.modules.whatsapp_send.mock import MockGateway
from app.modules.whatsapp_send.models import WhatsAppAccount, WhatsAppApp
from app.modules.whatsapp_send.twilio import TwilioGateway

log = logging.getLogger(__name__)


def _meta(db: Session, account: WhatsAppAccount) -> MetaGateway:
    return MetaGateway(account, meta_keys(db)[1], _open(account.token_enc))


# Every way to send. A clinic's row names one of these; without a row the server's WHATSAPP_PROVIDER counts.
PROVIDERS = {
    "mock": lambda db, account: MockGateway(),
    "twilio": lambda db, account: TwilioGateway(),
    "meta": _meta,
}


def _open(value: str | None) -> str:
    try:
        return decrypt_secret(value) if value else ""
    except InvalidToken:  # SECRETS_KEY changed since it was saved
        log.error("a stored WhatsApp key cannot be read: enter it again in the admin panel")
        return ""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_account(db: Session, tenant_id: uuid.UUID) -> WhatsAppAccount | None:
    return db.scalar(select(WhatsAppAccount).where(WhatsAppAccount.tenant_id == tenant_id))


def gateway(db: Session, tenant: tenancy.Tenant) -> Gateway:
    """How this clinic sends WhatsApp messages now."""
    row = get_account(db, tenant.id)
    return PROVIDERS[row.provider if row else get_settings().whatsapp_provider](db, row)


def managed_number(db: Session, tenant: tenancy.Tenant) -> str | None:
    """The clinic's number when the provider decides it (Meta). The clinic can switch it on and off, not change it."""
    row = get_account(db, tenant.id)
    return row.number if row and row.provider == "meta" else None


def expected_accounts(db: Session) -> tuple[str, dict[uuid.UUID, str]]:
    """Whose approvals count: (for clinics without their own setup, per clinic). See Gateway.account."""
    own = {}
    for row in db.scalars(select(WhatsAppAccount)):
        own[row.tenant_id] = f"meta:{row.account_ref}" if row.provider == "meta" else row.provider
    return get_settings().whatsapp_provider, own


def usable(gw: Gateway, approved_for: str | None) -> bool:
    """May a wording that was approved for one account be used by this one? Test mode delivers nothing, so it takes any."""
    return gw.account in ("mock", approved_for)


# ---------- the Meta app (one for all clinics) ----------

def meta_app(db: Session) -> WhatsAppApp | None:
    return db.get(WhatsAppApp, "meta")


def meta_keys(db: Session) -> tuple[str, str, str]:
    """(app id, app secret, verify token). Empty when nobody has set them."""
    row = meta_app(db)
    try:
        keys = json.loads(_open(row.secrets_enc) or "{}") if row else {}
    except ValueError:
        keys = {}
    return (row.app_id if row else ""), keys.get("app_secret", ""), keys.get("verify_token", "")


def save_meta_app(db: Session, app_id: str, app_secret: str, by: str) -> WhatsAppApp:
    """`app_secret` may be empty: the saved one is kept."""
    old_id, old_secret, verify = meta_keys(db)
    app_id, app_secret = app_id.strip(), app_secret.strip() or (old_secret if app_id.strip() == old_id else "")
    if not re.fullmatch(r"\d{5,30}", app_id):
        raise SetupError("The app ID is a number. Copy it from the Meta app: App settings > Basic")
    if not app_secret:
        raise SetupError("Enter the app secret")
    if old_id and app_id != old_id and db.scalar(select(WhatsAppAccount.id).where(WhatsAppAccount.provider == "meta").limit(1)):
        raise SetupError("Clinics are connected through the current Meta app. Move them to another provider first")
    name = meta.check_app(app_id, app_secret)
    row = meta_app(db) or WhatsAppApp(provider="meta")
    row.app_id, row.name, row.updated_by, row.updated_at = app_id, name[:200], by, _now()
    row.secrets_enc = encrypt_secret(json.dumps({"app_secret": app_secret, "verify_token": verify or secrets.token_urlsafe(24)}))
    db.add(row)
    db.flush()
    return row


# ---------- one clinic ----------

def connect_meta(db: Session, tenant: tenancy.Tenant, *, account_ref: str, sender_ref: str, token: str, by: str) -> WhatsAppAccount:
    """Try the keys at Meta, then save them. `token` may be empty: the saved one is used again."""
    app_id, app_secret, _ = meta_keys(db)
    if not app_secret:
        raise SetupError("Save the Meta app first")
    account_ref, sender_ref = account_ref.strip(), sender_ref.strip()
    if not re.fullmatch(r"\d{5,30}", account_ref) or not re.fullmatch(r"\d{5,30}", sender_ref):
        raise SetupError("Both IDs are numbers. Copy them from the Meta app: WhatsApp > API Setup")
    row = get_account(db, tenant.id)
    token = token.strip() or (_open(row.token_enc) if row else "")
    if not token:
        raise SetupError("Enter the access token")
    other = db.scalar(select(WhatsAppAccount).where(WhatsAppAccount.sender_ref == sender_ref, WhatsAppAccount.tenant_id != tenant.id))
    if other is not None:
        raise SetupError("This number is already used by another clinic")
    found = meta.check_account(app_id, app_secret, token, account_ref, sender_ref)
    try:
        number = tenancy.normalize_sms_number(found.pop("number"))
        if not number:
            raise SetupError("Meta did not say which phone number this is")
        tenancy.set_whatsapp_number(db, tenant, number)
    except ValueError as exc:
        raise SetupError(str(exc)) from None
    row = row or WhatsAppAccount(tenant_id=tenant.id)
    row.provider, row.number, row.account_ref, row.sender_ref = "meta", number, account_ref, sender_ref
    row.token_enc, row.info, row.problem, row.updated_by, row.updated_at = encrypt_secret(token), found, None, by, _now()
    db.add(row)
    db.flush()
    return row


def use_provider(db: Session, tenant: tenancy.Tenant, provider: str, by: str) -> None:
    """Move a clinic to another provider. Meta keys stay saved, so going back is one click.
    A number that belongs to Meta is taken off: the clinic enters the one it has at the new provider."""
    row = get_account(db, tenant.id)
    if provider == "meta" and not (row and row.token_enc):
        raise SetupError("Enter the clinic's keys first")
    if provider == "meta":
        connect_meta(db, tenant, account_ref=row.account_ref, sender_ref=row.sender_ref, token="", by=by)
        return
    if provider not in PROVIDERS:
        raise SetupError("Unknown provider")
    if row is not None and row.provider == "meta" and tenant.whatsapp_from_number == row.number:
        tenancy.set_whatsapp_number(db, tenant, None)
    row = row or WhatsAppAccount(tenant_id=tenant.id)
    row.provider, row.updated_by, row.updated_at = provider, by, _now()
    db.add(row)
    db.flush()


def forget(db: Session, tenant: tenancy.Tenant) -> bool:
    """Delete the clinic's own setup with its keys. The server's default counts again."""
    row = get_account(db, tenant.id)
    if row is None:
        return False
    if row.provider == "meta" and tenant.whatsapp_from_number == row.number:
        tenancy.set_whatsapp_number(db, tenant, None)
    db.delete(row)
    db.flush()
    return True


def tenant_by_sender(db: Session, sender_ref: str) -> tenancy.Tenant | None:
    """The clinic behind a number at Meta. Also after it moved to another provider: a STOP that comes late still counts."""
    row = db.scalar(select(WhatsAppAccount).where(WhatsAppAccount.sender_ref == sender_ref)) if sender_ref else None
    return tenancy.get_tenant(db, row.tenant_id) if row else None


def mark_account(db: Session, account_ref: str, problem: str | None) -> list[uuid.UUID]:
    """The provider told us that it lost, or has again, the clinic's account. Returns the clinics."""
    rows = db.scalars(select(WhatsAppAccount).where(WhatsAppAccount.account_ref == account_ref)).all()
    for row in rows:
        row.problem = problem
    db.flush()
    return [r.tenant_id for r in rows]


def problem(db: Session, tenant: tenancy.Tenant) -> str | None:
    """Why messages of this clinic will fail, as far as we know."""
    row = get_account(db, tenant.id)
    if row is None or row.provider != "meta":
        return None
    return row.problem or ("The access token has expired" if meta.expired((row.info or {}).get("token_expires_at")) else None)
