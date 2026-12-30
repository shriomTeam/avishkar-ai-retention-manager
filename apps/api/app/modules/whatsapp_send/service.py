"""Which WhatsApp provider a clinic uses, and the keys for it.

A clinic's own number at Meta is always the live row of whatsapp_accounts, whether the owner connected it (Connect
WhatsApp, see whatsapp_connect) or an admin typed the keys here. So both ways send the same way and show the same state.
"""

import functools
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
from app.modules import tenancy, whatsapp_connect
from app.modules.whatsapp_connect import WhatsAppAccount
from app.modules.whatsapp_send import meta
from app.modules.whatsapp_send.base import Gateway, SetupError
from app.modules.whatsapp_send.meta import MetaGateway
from app.modules.whatsapp_send.mock import MockGateway
from app.modules.whatsapp_send.models import WhatsAppApp, WhatsAppProvider
from app.modules.whatsapp_send.twilio import TwilioGateway

log = logging.getLogger(__name__)


def _is_mock(account: WhatsAppAccount) -> bool:
    """Connected in Connect WhatsApp's test mode (WHATSAPP_CONNECT_MODE=mock). Meta's own ids are numbers."""
    return account.waba_id.startswith("mock-")


def _meta(db: Session, account: WhatsAppAccount) -> Gateway:
    if _is_mock(account):
        return MockGateway()
    return MetaGateway(account.waba_id, account.phone_number_id, number_of(account), meta_keys(db)[1], _open(account.token_enc),
                       on_token_refused=functools.partial(whatsapp_connect.token_refused, db, account.id, account.token_enc))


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


def number_of(account: WhatsAppAccount) -> str | None:
    """Meta writes "+33 6 12 34 56 78", we use +33612345678. None when Meta did not give a full number."""
    try:
        return tenancy.normalize_sms_number(meta.plus(account.display_number))
    except ValueError:
        return None


def choice(db: Session, tenant_id: uuid.UUID) -> tuple[str, WhatsAppAccount | None]:
    """(the provider the clinic sends through, its account at Meta). The account may be saved but not in use."""
    row, account = db.get(WhatsAppProvider, tenant_id), whatsapp_connect.live(db, tenant_id)
    if row is None or (row.provider == "meta" and account is None):
        return get_settings().whatsapp_provider, account
    return row.provider, account


def _choose(db: Session, tenant_id: uuid.UUID, provider: str, by: str, by_admin: bool) -> None:
    row = db.get(WhatsAppProvider, tenant_id) or WhatsAppProvider(tenant_id=tenant_id)
    row.provider, row.by_admin, row.updated_by, row.updated_at = provider, by_admin, by[:320], _now()
    db.add(row)
    db.flush()


def gateway(db: Session, tenant: tenancy.Tenant) -> Gateway:
    """How this clinic sends WhatsApp messages now."""
    provider, account = choice(db, tenant.id)
    return PROVIDERS[provider](db, account)


def managed_number(db: Session, tenant: tenancy.Tenant) -> str | None:
    """The clinic's number when the provider decides it (Meta). The clinic can switch it on and off, not change it."""
    provider, account = choice(db, tenant.id)
    return number_of(account) if provider == "meta" else None


def setup(db: Session, tenant: tenancy.Tenant) -> str | None:
    """Which window the clinic opens on its Connections page. "connect": sign in with Meta. "number": the number an admin
    set up or a sender in Twilio, to switch on and off. None: WhatsApp is not offered on this server."""
    s, row, account = get_settings(), db.get(WhatsAppProvider, tenant.id), whatsapp_connect.live(db, tenant.id)
    if row is not None:
        return "number" if row.by_admin else "connect"
    if account is not None:
        return "connect"
    if tenant.whatsapp_from_number:
        return "number"
    if whatsapp_connect.available():
        return "connect"
    return "number" if s.whatsapp_provider != "mock" or s.env == "local" else None


def expected_accounts(db: Session) -> tuple[str, dict[uuid.UUID, str]]:
    """Whose approvals count: (for clinics without their own setup, per clinic). See Gateway.account."""
    default, own = get_settings().whatsapp_provider, {}
    accounts = {a.tenant_id: a for a in db.scalars(select(WhatsAppAccount).where(WhatsAppAccount.status != "disconnected"))}
    for row in db.scalars(select(WhatsAppProvider)):
        a = accounts.get(row.tenant_id)
        if row.provider != "meta":
            own[row.tenant_id] = row.provider
        elif a is not None:
            own[row.tenant_id] = "mock" if _is_mock(a) else f"meta:{a.waba_id}"
    return default, own


def usable(gw: Gateway, approved_for: str | None) -> bool:
    """May a wording that was approved for one account be used by this one? Test mode delivers nothing, so it takes any."""
    return gw.account in ("mock", approved_for)


# ---------- the Meta app (one for all clinics) ----------

def meta_app(db: Session) -> WhatsAppApp | None:
    return db.get(WhatsAppApp, "meta")


def on_server() -> bool:
    """The server has the Meta app in its settings (META_APP_ID and so on). Connect WhatsApp needs it there, so these win
    over keys typed in the admin panel: a token works only with the app it was made for."""
    return whatsapp_connect.server_keys() is not None


def meta_keys(db: Session) -> tuple[str, str, str]:
    """(app id, app secret, verify token). Empty when nobody has set them."""
    if keys := whatsapp_connect.server_keys():
        return keys
    row = meta_app(db)
    try:
        keys = json.loads(_open(row.secrets_enc) or "{}") if row else {}
    except ValueError:
        keys = {}
    return (row.app_id if row else ""), keys.get("app_secret", ""), keys.get("verify_token", "")


def save_meta_app(db: Session, app_id: str, app_secret: str, by: str) -> WhatsAppApp:
    """`app_secret` may be empty: the saved one is kept."""
    if on_server():
        raise SetupError("The Meta app is set in the server's settings. Change it there")
    old_id, old_secret, verify = meta_keys(db)
    app_id, app_secret = app_id.strip(), app_secret.strip() or (old_secret if app_id.strip() == old_id else "")
    if not re.fullmatch(r"\d{5,30}", app_id):
        raise SetupError("The app ID is a number. Copy it from the Meta app: App settings > Basic")
    if not app_secret:
        raise SetupError("Enter the app secret")
    if old_id and app_id != old_id and db.scalar(select(WhatsAppAccount.id).where(
            WhatsAppAccount.status != "disconnected", ~WhatsAppAccount.waba_id.startswith("mock-")).limit(1)):
        raise SetupError("Clinics are connected through the current Meta app. Delete their Meta keys first")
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
    waba_id, phone_id = account_ref.strip(), sender_ref.strip()
    if not re.fullmatch(r"\d{5,30}", waba_id) or not re.fullmatch(r"\d{5,30}", phone_id):
        raise SetupError("Both IDs are numbers. Copy them from the Meta app: WhatsApp > API Setup")
    a = whatsapp_connect.live(db, tenant.id, lock=True)
    token = token.strip() or (_open(a.token_enc) if a else "")
    if not token:
        raise SetupError("Enter the access token")
    if db.scalar(select(WhatsAppAccount.id).where(
            WhatsAppAccount.status != "disconnected", WhatsAppAccount.tenant_id != tenant.id,
            (WhatsAppAccount.waba_id == waba_id) | (WhatsAppAccount.phone_number_id == phone_id)).limit(1)):
        raise SetupError("This number or WhatsApp account is already used by another clinic")
    found = meta.check_account(app_id, app_secret, token, waba_id, phone_id)
    try:
        number = tenancy.normalize_sms_number(found["number"])
        if not number:
            raise SetupError("Meta did not say which phone number this is")
        tenancy.set_whatsapp_number(db, tenant, number)
    except ValueError as exc:
        raise SetupError(str(exc)) from None
    now = _now()
    if a is None:
        a = WhatsAppAccount(tenant_id=tenant.id, coexistence=False)
    elif a.phone_number_id != phone_id:  # what we knew about the other number
        a.coexistence, a.pin_enc, a.registered_at, a.business_id = False, None, None, None
    a.waba_id, a.phone_number_id, a.token_enc = waba_id, phone_id, encrypt_secret(token)
    a.display_number, a.verified_name = number, found["verified_name"][:200] or None
    a.quality, a.token_expires_at = found["quality"][:16] or None, found["token_expires_at"]
    a.status, a.failed_step, a.last_error = "connected", None, None
    a.token_verified_at = a.webhook_subscribed_at = a.connected_at = now
    a.connected_by = f"platform admin {by}"[:200]
    db.add(a)
    db.flush()
    _choose(db, tenant.id, "meta", by, by_admin=True)
    return a


def use_connected(db: Session, tenant: tenancy.Tenant, by: str, *, retried: bool = False) -> bool:
    """The owner finished Connect WhatsApp: the clinic sends from that number from now on.
    `retried`: only the last steps were run again, so a choice that an admin made meanwhile stays."""
    a = whatsapp_connect.live(db, tenant.id)
    if a is None or a.status != "connected" or (retried and db.get(WhatsAppProvider, tenant.id) is not None):
        return False
    a.quality = None  # said something about earlier keys. When the token ends was read while connecting
    number = number_of(a)
    if number is None:
        log.warning("a clinic connected WhatsApp, but Meta gave no full phone number")
    try:
        tenancy.set_whatsapp_number(db, tenant, number)
    except ValueError as exc:
        raise SetupError(str(exc)) from None
    _choose(db, tenant.id, "meta", by, by_admin=False)
    return True


def use_provider(db: Session, tenant: tenancy.Tenant, provider: str, by: str) -> None:
    """Move a clinic to another provider. Meta keys stay saved, so going back is one click.
    A number that belongs to Meta is taken off: the clinic enters the one it has at the new provider."""
    if provider not in PROVIDERS:
        raise SetupError("Unknown provider")
    a = whatsapp_connect.live(db, tenant.id)
    if provider == "meta":
        if a is None or not a.token_enc:
            raise SetupError("Enter the clinic's keys first")
        if not _is_mock(a):
            connect_meta(db, tenant, account_ref=a.waba_id, sender_ref=a.phone_number_id, token="", by=by)
            return
        tenancy.set_whatsapp_number(db, tenant, number_of(a))
    elif a is not None and tenant.whatsapp_from_number and tenant.whatsapp_from_number == number_of(a):
        tenancy.set_whatsapp_number(db, tenant, None)
    _choose(db, tenant.id, provider, by, by_admin=True)


def disconnect(db: Session, tenant: tenancy.Tenant, by: str) -> None:
    """Forget the clinic's number at Meta. A clinic that sends through another provider keeps doing so.
    Raises whatsapp_connect.ConnectError when nothing is connected."""
    a, row = whatsapp_connect.live(db, tenant.id), db.get(WhatsAppProvider, tenant.id)
    number = number_of(a) if a else None
    whatsapp_connect.disconnect(db, tenant.id, by)
    if number and tenant.whatsapp_from_number == number:
        tenancy.set_whatsapp_number(db, tenant, None)
    if row is not None and row.provider == "meta":
        db.delete(row)
        db.flush()


def forget(db: Session, tenant: tenancy.Tenant, by: str) -> bool:
    """Delete the clinic's own setup with its keys. The server's default counts again."""
    account, found = whatsapp_connect.live(db, tenant.id), False
    if account is not None:
        disconnect(db, tenant, by)
        found = True
    if (row := db.get(WhatsAppProvider, tenant.id)) is not None:
        db.delete(row)
        db.flush()
        found = True
    return found


def tenant_by_sender(db: Session, phone_number_id: str) -> tenancy.Tenant | None:
    """The clinic behind a number at Meta. Also after it was disconnected: a STOP that comes late still counts."""
    if not phone_number_id:
        return None
    a = db.scalars(select(WhatsAppAccount).where(WhatsAppAccount.phone_number_id == phone_number_id).order_by(
        WhatsAppAccount.status == "disconnected", WhatsAppAccount.created_at.desc()).limit(1)).first()
    return tenancy.get_tenant(db, a.tenant_id) if a else None


WORDS = {
    "access_removed": "Meta disconnected this number. Connect it again",
    "invalid_token": "The access token does not work any more. Enter a new one",
    "account_restricted": "Meta restricted this WhatsApp account. Check it in WhatsApp Manager",
}


def needs_reconnect(db: Session, tenant: tenancy.Tenant) -> bool:
    """Meta does not take the clinic's access token any more: nothing can go out until somebody connects again."""
    provider, a = choice(db, tenant.id)
    return provider == "meta" and whatsapp_connect.state(a) == "needs_reconnect"


def problem(db: Session, tenant: tenancy.Tenant) -> str | None:
    """Why messages of this clinic will fail, as far as we know."""
    provider, a = choice(db, tenant.id)
    if provider != "meta":
        return None
    if a.status != "connected":
        return WORDS.get(a.last_error or "", "The connection to Meta is not finished")
    return "The access token has expired" if whatsapp_connect.state(a) == "needs_reconnect" else None
