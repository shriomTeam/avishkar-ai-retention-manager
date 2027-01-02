"""Connect a clinic's own WhatsApp number (Embedded Signup). The server decides what is true.

Nothing the browser sends is trusted: the code is exchanged here, then Meta is asked whether the token really has the
account, and whether the number really belongs to it. Each later step is safe to run again, and a row says "connected"
only when every step has worked.
"""

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from cryptography.fernet import InvalidToken
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.events import emit
from app.core.security import decrypt_secret, encrypt_secret
from app.modules import audit
from app.modules.whatsapp_connect import coexistence as coex
from app.modules.whatsapp_connect import meta
from app.modules.whatsapp_connect.meta import MetaError
from app.modules.whatsapp_connect.models import WhatsAppAccount, WhatsAppWebhookSeen

NOT_AVAILABLE = "WhatsApp is not available yet"
IN_USE = "This WhatsApp number or account is already in use and cannot be connected here"
ALREADY = "WhatsApp is already connected. Disconnect it first"
NOT_CONNECTED = "WhatsApp is not connected"
ELSEWHERE = "This number sends to another site. Confirm that you want to move it here"
RECONNECT = "Sign in with Meta again to reconnect"
CODE_ERRORS = {
    "expired_code": "The sign-in window expired. Start again",
    "invalid_code": "Meta did not accept the sign-in. Start again",
    "invalid_token": "Meta did not accept the sign-in. Start again",
    "failed": "Could not reach Meta. Try again in a minute",
    "pin_required": "Could not reach Meta. Try again in a minute",
}
NO_ACCESS = "That WhatsApp account is not available with this sign-in"
NOT_ON_ACCOUNT = "That number does not belong to that WhatsApp account"
NOT_OFFERED = "Keeping the number in the WhatsApp Business app is not available yet"
CHOOSE_APP = "This number is in the WhatsApp Business app. Choose to keep it in the app, then sign in again"
APP_NOT_CONFIRMED = "Meta did not confirm that this number is in the WhatsApp Business app. Try again in a minute"
NO_APP_NUMBER = "Meta did not say which number is in the WhatsApp Business app. Try again in a minute"

LOST_EVENTS = {"PARTNER_REMOVED", "PARTNER_APP_UNINSTALLED", "ACCOUNT_DELETED", "ACCOUNT_OFFBOARDED"}
BACK_EVENTS = {"ACCOUNT_RECONNECTED"}
RESTRICTED_EVENTS = {"DISABLED_UPDATE", "ACCOUNT_VIOLATION", "ACCOUNT_RESTRICTION"}
SEEN_DAYS = 7
RENEW_BEFORE = timedelta(days=14)


class ConnectError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def available() -> bool:
    return meta.mode() != "off"


def config() -> dict:
    """What the browser needs to open Meta's window. No secret in here."""
    s = get_settings()
    m = meta.mode(s)
    return {
        "available": m != "off",
        "mode": m,
        "app_id": meta._val(s.meta_app_id) if m == "meta" else ("mock" if m == "mock" else ""),
        "config_id": meta._val(s.meta_es_config_id) if m == "meta" else "",
        "coexistence": s.whatsapp_coexistence and m != "off",
        "graph_version": s.meta_graph_version,
    }


def live(db: Session, tenant_id: uuid.UUID, lock: bool = False) -> WhatsAppAccount | None:
    stmt = select(WhatsAppAccount).where(
        WhatsAppAccount.tenant_id == tenant_id, WhatsAppAccount.status != "disconnected"
    )
    return db.scalars(stmt.with_for_update() if lock else stmt).first()


def state(a: WhatsAppAccount) -> str:
    """The account's status, and "needs_reconnect" as soon as its token has ended, also when nothing was sent since."""
    ended = a.token_expires_at is not None and a.token_expires_at <= _now()
    return "needs_reconnect" if ended and a.status == "connected" else a.status


def ends_soon(a: WhatsAppAccount) -> bool:
    """The owner may sign in again before the token ends, so that messages never stop."""
    return a.token_expires_at is not None and a.token_expires_at <= _now() + RENEW_BEFORE


def token_refused(db: Session, account_id: uuid.UUID, token_enc: str | None) -> bool:
    """Meta answered that this token does not work (error 190). The clinic has to connect again; until then nothing is sent.
    Does nothing when the token was replaced meanwhile. Returns whether the account changed."""
    a = db.scalars(select(WhatsAppAccount).where(WhatsAppAccount.id == account_id).with_for_update()
                   .execution_options(populate_existing=True)).first()
    if a is None or a.status != "connected" or a.token_enc != token_enc:
        return False
    a.status, a.last_error, a.failed_step = "needs_reconnect", "invalid_token", None
    emit("whatsapp_disconnected", severity="WARNING", tenant_id=a.tenant_id)
    audit.record(db, a.tenant_id, "whatsapp_status", "WhatsApp connection changed status", actor_type="system")
    db.flush()
    return True


def view(a: WhatsAppAccount | None) -> dict:
    """The only shape that leaves the server. No token, no PIN, no raw error."""
    if a is None or a.status == "disconnected":
        return {"state": "not_connected" if available() else "unavailable"}
    return {
        "state": state(a),
        "display_number": a.display_number,
        "verified_name": a.verified_name,
        "coexistence": a.coexistence,
        "sync": coex.view(a),
        "waba_id": a.waba_id,
        "phone_number_id": a.phone_number_id,
        "business_id": a.business_id,
        "failed_step": a.failed_step,
        "error": a.last_error or ("invalid_token" if state(a) == "needs_reconnect" else None),
        "needs_pin": a.last_error == "pin_required",
        "reconnect_by": a.token_expires_at.isoformat() if ends_soon(a) else None,
        "connected_at": a.connected_at.isoformat() if a.connected_at else None,
    }


def card(db: Session, tenant_id: uuid.UUID) -> dict:
    """The WhatsApp row on the Connections page."""
    v = view(live(db, tenant_id))
    return {
        "key": "whatsapp",
        "name": "WhatsApp Business",
        "logo": "WA",
        "state": v["state"],
        "healthy": v["state"] == "connected" and not v.get("reconnect_by"),
        "status_label": v["state"],
        "reconnect_by": v.get("reconnect_by"),
    }


def _new_pin() -> str:
    while True:
        pin = f"{100000 + secrets.randbelow(900000)}"
        if pin != meta.MOCK_PIN:
            return pin


def _earlier_pin(db: Session, tenant_id: uuid.UUID, phone_number_id: str) -> str | None:
    return db.scalars(
        select(WhatsAppAccount.pin_enc)
        .where(
            WhatsAppAccount.tenant_id == tenant_id,
            WhatsAppAccount.phone_number_id == phone_number_id,
            WhatsAppAccount.status == "disconnected",
            WhatsAppAccount.pin_enc.is_not(None),
        )
        .order_by(WhatsAppAccount.disconnected_at.desc().nullslast(), WhatsAppAccount.created_at.desc())
        .limit(1)
    ).first()


def _still_held(api, a: WhatsAppAccount) -> bool:
    """Is a new sign-in only a renewal of the token? Yes when the token we hold still reaches the account, or ended on
    the date Meta had given. A token refused before its time was taken away, so the sign-in is a new onboarding."""
    if not a.token_enc:
        return False
    if a.token_expires_at is not None and a.token_expires_at <= _now():
        return True
    try:
        return a.waba_id in api.wabas_of_token(decrypt_secret(a.token_enc))
    except InvalidToken:
        return False
    except MetaError as e:
        if e.code == "invalid_token":
            return False
        raise  # not known: nothing is saved, and the owner tries again


def _revoked_key(tenant_id: uuid.UUID, message_id: str) -> str:
    return hashlib.sha256(f"revoked:{tenant_id}:{message_id}".encode()).hexdigest()


def hold_message_id(db: Session, tenant_id: uuid.UUID, message_id: str) -> None:
    """Until the transaction ends, no other one handles this message id: a message and its deletion can come at once."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(_revoked_key(tenant_id, message_id), 0))))


def remember_revoked(db: Session, tenant_id: uuid.UUID, message_id: str) -> None:
    """The clinic deleted this message. Kept as a fingerprint of its id, for a message that arrives after its deletion."""
    db.execute(pg_insert(WhatsAppWebhookSeen).values(key=_revoked_key(tenant_id, message_id), seen_at=_now())
               .on_conflict_do_nothing(index_elements=["key"]))


def was_revoked(db: Session, tenant_id: uuid.UUID, message_id: str) -> bool:
    return db.get(WhatsAppWebhookSeen, _revoked_key(tenant_id, message_id)) is not None


def connect(
    db: Session,
    tenant_id: uuid.UUID,
    email: str,
    code: str,
    waba_id: str,
    phone_number_id: str | None,
    coexistence: bool,
) -> WhatsAppAccount:
    """`phone_number_id` may be missing for a number on the Business app: Meta's window does not always say it."""
    if not available():
        raise ConnectError(NOT_AVAILABLE, 503)
    offered = get_settings().whatsapp_coexistence
    if coexistence and not offered:
        raise ConnectError(NOT_OFFERED, 400)
    if meta.mode() == "meta" and not (waba_id.isdigit() and (phone_number_id or "0").isdigit()):
        raise ConnectError(NO_ACCESS, 400)
    own = live(db, tenant_id, lock=True)
    # No onboarding on record: Meta ended it, and may have said "reconnected" before this sign-in got here
    ended = own is not None and coexistence and own.coexistence and own.onboarded_at is None
    if own is not None and state(own) == "connected" and not ends_soon(own) and not ended:
        raise ConnectError(ALREADY, 409)

    # Nothing is saved until Meta has confirmed the account and the number for this token.
    api = meta.client()
    try:
        token = api.exchange_code(code)
        if waba_id not in api.wabas_of_token(token):
            raise ConnectError(NO_ACCESS, 403)
        numbers = api.waba_phone_numbers(token, waba_id)
        if phone_number_id is None:
            on_app = [str(p.get("id")) for p in numbers[:20] if api.app_status(token, str(p.get("id")))[0]]
            if len(on_app) != 1:
                raise ConnectError(NO_APP_NUMBER, 502)
            phone_number_id = on_app[0]
        phone = next((p for p in numbers if str(p.get("id")) == phone_number_id), None)
        if phone is None:
            raise ConnectError(NOT_ON_ACCOUNT, 403)
        # Meta decides whether the number is on the app, not the browser. Asked here only where the site offers
        # coexistence. Everywhere, it is asked again right before a registration (_run_steps).
        if offered:
            on_app, platform = api.app_status(token, phone_number_id)
            if on_app and not coexistence:
                raise ConnectError(CHOOSE_APP, 400)
            if coexistence and not (on_app and platform == "CLOUD_API"):
                raise ConnectError(APP_NOT_CONFIRMED, 502)
        renewal = (own is not None and coexistence and own.coexistence and own.onboarded_at is not None
                   and own.phone_number_id == phone_number_id and _still_held(api, own))
        business_id = api.business_id(token, waba_id)
        expires_at = api.token_expires_at(token)
    except MetaError as e:
        raise ConnectError(
            CODE_ERRORS.get(e.code, CODE_ERRORS["failed"]), 400 if e.code != "failed" else 502
        ) from None

    other = db.scalars(
        select(WhatsAppAccount.id).where(
            WhatsAppAccount.status != "disconnected",
            WhatsAppAccount.tenant_id != tenant_id,
            (WhatsAppAccount.waba_id == waba_id) | (WhatsAppAccount.phone_number_id == phone_number_id),
        )
    ).first()
    if other is not None:
        raise ConnectError(IN_USE, 409)

    now = _now()
    try:
        with db.begin_nested():  # a lost race on the unique index must not spoil the whole request
            a = own or WhatsAppAccount(tenant_id=tenant_id, waba_id=waba_id, phone_number_id=phone_number_id)
            same_number = (
                own is not None and own.phone_number_id == phone_number_id and own.coexistence == coexistence
            )
            a.waba_id, a.phone_number_id, a.business_id = waba_id, phone_number_id, business_id
            a.display_number = str(phone.get("display_phone_number") or "")[:40] or None
            a.verified_name = str(phone.get("verified_name") or "")[:200] or None
            a.coexistence = coexistence
            a.token_enc = encrypt_secret(token)
            a.token_verified_at, a.token_expires_at = now, expires_at
            if not same_number:  # nothing done for an earlier number counts for this one
                a.webhook_subscribed_at = a.connected_at = None
                a.registered_at = None
                a.pin_enc = None
            if coexistence and not renewal:  # a new onboarding: both syncs are due
                coex.start(a)
            elif not coexistence:
                coex.clear(a)
            if coexistence:
                a.pin_enc = a.registered_at = None
            elif a.pin_enc is None:
                # Disconnecting keeps the PIN. This clinic's own earlier PIN for this very number is the one Meta
                # knows, so it is reused. A new number, or another clinic's number, gets a fresh one.
                a.pin_enc = _earlier_pin(db, tenant_id, phone_number_id) or encrypt_secret(_new_pin())
            a.status, a.failed_step, a.last_error, a.connected_by = "connecting", None, None, email[:200]
            db.add(a)
            db.flush()
    except IntegrityError:
        raise ConnectError(IN_USE, 409) from None
    return _run_steps(db, a, email)


def _run_steps(db: Session, a: WhatsAppAccount, email: str) -> WhatsAppAccount:
    api = meta.client()
    token = decrypt_secret(a.token_enc or "")
    now = _now()
    step, confirmed = "token", a.webhook_subscribed_at
    try:
        step = "subscribe"  # asked every time: Meta may have dropped the subscription since
        a.webhook_subscribed_at = None
        api.subscribe(token, a.waba_id, a.phone_number_id)
        a.webhook_subscribed_at = confirmed or now
        if (
            not a.coexistence and a.registered_at is None
        ):  # a number on the Business app is already registered
            step = "register"
            if api.app_status(token, a.phone_number_id)[0]:  # a number on the app is never registered
                a.status, a.failed_step, a.last_error = "needs_attention", step, "on_business_app"
                try:  # it was not chosen as one: its chats must not come here
                    api.unsubscribe(token, a.waba_id, a.phone_number_id)
                    a.webhook_subscribed_at = None
                except MetaError:
                    pass  # Disconnect tries again
                db.flush()
                return a
            api.register(token, a.phone_number_id, decrypt_secret(a.pin_enc or ""))
            a.registered_at = now
        step = "check"  # earlier steps may be old. Ask Meta now, so a restricted account is never shown as connected
        if api.can_send(token, a.phone_number_id) == "BLOCKED":
            a.status, a.failed_step, a.last_error = "needs_attention", "check", "account_restricted"
            db.flush()
            return a
    except MetaError as e:
        a.failed_step = step
        if e.code == "invalid_token":
            a.status, a.last_error = "needs_reconnect", "invalid_token"
        elif e.code == "pin_required":
            a.status, a.last_error = "needs_attention", "pin_required"
        else:
            a.status, a.last_error = "needs_attention", f"{step}_failed"
        a.checked_at = None  # the regular check looks at it next
        if step == "subscribe" and e.temporary and a.connected_at:
            a.last_error = "webhook_retry"  # queued messages wait, they are not blocked
            if getattr(e, "arrives", True):
                a.webhook_subscribed_at = confirmed
        db.flush()
        return a
    a.status, a.failed_step, a.last_error, a.connected_at = "connected", None, None, now
    audit.record(
        db, a.tenant_id, "whatsapp_connected", "WhatsApp number connected", actor_type="user", actor_id=email
    )
    db.flush()
    return a


def retry(
    db: Session, tenant_id: uuid.UUID, email: str, pin: str | None = None, move: bool = False
) -> WhatsAppAccount:
    """`move`: the owner agreed to take the number over from the other site."""
    a = live(db, tenant_id, lock=True)
    if a is None:
        raise ConnectError(NOT_CONNECTED, 404)
    if state(a) == "connected":
        return a
    if state(a) == "needs_reconnect":
        raise ConnectError(RECONNECT, 409)
    if not available():
        raise ConnectError(NOT_AVAILABLE, 503)
    elsewhere = a.last_error == "webhook_elsewhere"
    if elsewhere and not move:
        raise ConnectError(ELSEWHERE, 409)
    if pin and not a.coexistence:  # the owner knows the number's existing PIN
        a.pin_enc = encrypt_secret(pin)
        a.registered_at = None
    a = _run_steps(db, a, email)
    if elsewhere and a.status == "needs_attention" and a.failed_step == "subscribe":
        a.last_error = "webhook_elsewhere"  # it did not move: ask again next time
        db.flush()
    return a


def disconnect(db: Session, tenant_id: uuid.UUID, email: str) -> None:
    a = live(db, tenant_id, lock=True)
    if a is None:
        raise ConnectError(NOT_CONNECTED, 404)
    if a.token_enc and available():
        try:
            meta.client().unsubscribe(
                decrypt_secret(a.token_enc), a.waba_id, a.phone_number_id, elsewhere=a.last_error == "webhook_elsewhere"
            )
        except (MetaError, InvalidToken):
            pass  # the token may be revoked already. Our side is cleaned up either way
    a.token_enc = None  # the PIN stays (encrypted): the number keeps it at Meta, and a reconnect needs it
    a.status, a.disconnected_at = "disconnected", _now()
    audit.record(
        db,
        tenant_id,
        "whatsapp_disconnected",
        "WhatsApp number disconnected",
        actor_type="user",
        actor_id=email,
    )
    db.flush()


# ---------- webhooks ----------


def _find(db: Session, waba_id: str | None, phone_id: str | None) -> WhatsAppAccount | None:
    live_rows = WhatsAppAccount.status != "disconnected"
    if waba_id:
        a = db.scalars(select(WhatsAppAccount).where(live_rows, WhatsAppAccount.waba_id == waba_id)).first()
        if a:
            return a
    if phone_id:
        return db.scalars(
            select(WhatsAppAccount).where(live_rows, WhatsAppAccount.phone_number_id == phone_id)
        ).first()
    return None


def _text(v) -> str | None:
    return str(v) if isinstance(v, (str, int)) and str(v) else None


def _is_restriction(event: str, value: dict) -> bool:
    """Does this event say the account is now restricted? Meta also uses these events to say it is lifted."""
    if event == "DISABLED_UPDATE":  # ban_info.waba_ban_state is DISABLE, SCHEDULE_FOR_DISABLE or REINSTATE
        info = value.get("ban_info") if isinstance(value.get("ban_info"), dict) else {}
        return info.get("waba_ban_state") != "REINSTATE"
    if event == "ACCOUNT_RESTRICTION":  # restriction_info lists what is active. An empty list means none
        return value.get("restriction_info") != []
    return True


def _account_events(payload) -> list[tuple[str | None, str | None, str]]:
    """(waba id, phone number id, event) for each account status event. Everything else is left unread.

    Partner events (PARTNER_REMOVED ...) carry the account in value.waba_info.waba_id, and entry.id is then not the
    account. Other events (ACCOUNT_DELETED, DISABLED_UPDATE ...) carry no waba_info, and entry.id is the account.
    """
    found = []
    entries = payload.get("entry") if isinstance(payload, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict) or change.get("field") != "account_update":
                continue
            value = change.get("value") if isinstance(change.get("value"), dict) else {}
            event = value.get("event")
            if event not in LOST_EVENTS | RESTRICTED_EVENTS | BACK_EVENTS:
                continue
            if event in RESTRICTED_EVENTS and not _is_restriction(event, value):
                continue  # a reinstatement or an empty restriction list is good news, not a restriction
            info = value.get("waba_info") if isinstance(value.get("waba_info"), dict) else {}
            meta_ = value.get("metadata") if isinstance(value.get("metadata"), dict) else {}
            found.append(
                (
                    _text(info.get("waba_id")) or _text(entry.get("id")),
                    _text(meta_.get("phone_number_id")),
                    event,
                )
            )
    return found


def handle_webhook(db: Session, raw: bytes) -> int:
    """Apply the account status events in one signed webhook. Returns how many accounts changed.

    Message and delivery events are left to whatsapp_send. The "seen" mark and the state change share one
    transaction, so a webhook that fails halfway is processed again when Meta retries.
    """
    try:
        payload = json.loads(raw)
    except ValueError:
        return 0
    coex.history_declined(db, payload)  # the one thing read of a history webhook
    events = _account_events(payload)
    if not events:
        return 0
    key = hashlib.sha256(raw).hexdigest()
    marked = db.execute(
        pg_insert(WhatsAppWebhookSeen)
        .values(key=key, seen_at=_now())
        .on_conflict_do_nothing(index_elements=["key"])
        .returning(WhatsAppWebhookSeen.key)
    ).first()
    if marked is None:
        return 0  # Meta sent the same webhook again
    db.execute(
        delete(WhatsAppWebhookSeen).where(WhatsAppWebhookSeen.seen_at < _now() - timedelta(days=SEEN_DAYS))
    )
    changed = 0
    for waba_id, phone_id, event in events:
        a = _find(db, waba_id, phone_id)
        if a is None:  # not one of ours
            continue
        if event in LOST_EVENTS:
            coex.clear(a)  # the onboarding is over: the next sign-in syncs again
            a.status, a.last_error, a.failed_step = "needs_reconnect", "access_removed", None
            emit("whatsapp_disconnected", severity="WARNING", tenant_id=a.tenant_id)
        elif event in BACK_EVENTS:
            # It says nothing about other problems, and nothing about where Meta sends this account's messages.
            if a.last_error != "access_removed" or a.webhook_subscribed_at is None:
                continue
            a.status, a.last_error, a.failed_step = "connected", None, None
            emit("whatsapp_reconnected", severity="WARNING", tenant_id=a.tenant_id)
        elif a.status == "connected":
            a.status, a.last_error, a.failed_step = "needs_attention", "account_restricted", None
        else:
            continue
        audit.record(
            db, a.tenant_id, "whatsapp_status", "WhatsApp connection changed status", actor_type="system"
        )
        changed += 1
    db.flush()
    return changed
