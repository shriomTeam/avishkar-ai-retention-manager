"""A number that stays in the WhatsApp Business app ("coexistence"): the two syncs Meta wants, each sent once.

Meta wants both asked for within 24 hours of the clinic's sign-in, and takes each request only once. We ask, and we
keep nothing of what they would bring: old chats and the phone's contacts are never read (see whatsapp_send.events).
https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users/
"""

import logging
from datetime import datetime, timedelta, timezone

from cryptography.fernet import InvalidToken
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.security import decrypt_secret
from app.modules.whatsapp_connect import meta
from app.modules.whatsapp_connect.models import WhatsAppAccount

log = logging.getLogger(__name__)
SYNCS = (("contacts", "smb_app_state_sync"), ("history", "history"))  # in this order
WINDOW = timedelta(hours=24)
RETRY_AFTER = timedelta(minutes=4)  # the scheduler calls more often than this
STUCK_AFTER = timedelta(minutes=10)  # a call takes seconds: still "sending" means we stopped before the answer
OPEN = ("pending", "sending", "failed")  # still something to do
DECLINED_CODE = 2593109  # in a history webhook: the clinic chose not to share its chats


def _now() -> datetime:
    return datetime.now(timezone.utc)


def start(a: WhatsAppAccount) -> None:
    """The clinic has just come through Meta's flow for the Business app: both syncs are due."""
    a.onboarded_at = _now()
    a.contacts_sync_state = a.history_sync_state = "pending"
    a.contacts_sync_at = a.history_sync_at = None


def clear(a: WhatsAppAccount) -> None:
    a.onboarded_at = a.contacts_sync_at = a.history_sync_at = None
    a.contacts_sync_state = a.history_sync_state = None


def view(a: WhatsAppAccount) -> dict | None:
    if not a.coexistence or a.onboarded_at is None:
        return None
    ends = a.onboarded_at + WINDOW
    over = _now() >= ends

    def shown(state):
        return "expired" if over and state in ("pending", "failed") else state

    return {"contacts": shown(a.contacts_sync_state), "history": shown(a.history_sync_state),
            "deadline": ends.isoformat()}


def _locked(db: Session, account_id, wait: bool = False) -> WhatsAppAccount | None:
    """`wait`: stay until another holder of the row is done. Without it, a held row is left for the next run."""
    return db.scalars(
        select(WhatsAppAccount).where(WhatsAppAccount.id == account_id, WhatsAppAccount.status != "disconnected")
        .with_for_update(skip_locked=not wait).execution_options(populate_existing=True)
    ).first()


def run_syncs(db: Session, limit: int = 50) -> int:
    """Send the syncs that are due. Returns how many calls went to Meta. Commits as it goes."""
    query = select(WhatsAppAccount.id).where(
        WhatsAppAccount.status != "disconnected",
        WhatsAppAccount.coexistence.is_(True),
        or_(WhatsAppAccount.contacts_sync_state.in_(OPEN), WhatsAppAccount.history_sync_state.in_(OPEN)),
    ).order_by(WhatsAppAccount.onboarded_at).limit(limit)
    if meta.mode() != "mock":
        query = query.where(~WhatsAppAccount.waba_id.startswith("mock-"))
    sent = 0
    for account_id in db.scalars(query).all():
        for kind, sync_type in SYNCS:
            sent += _sync(db, account_id, kind, sync_type)
    return sent


def _sync(db: Session, account_id, kind: str, sync_type: str) -> int:
    """One sync of one number. "sending" is saved before the call, so that no other run, and no run after a crash, can
    send it a second time."""
    state_col, at_col = f"{kind}_sync_state", f"{kind}_sync_at"
    a = _locked(db, account_id)
    if a is None or a.onboarded_at is None or getattr(a, state_col) not in OPEN:
        db.commit()
        return 0
    state, last, now = getattr(a, state_col), getattr(a, at_col), _now()
    token = None
    if state == "sending":
        if last is None or last <= now - STUCK_AFTER:
            setattr(a, state_col, "unconfirmed")
    elif now >= a.onboarded_at + WINDOW:
        setattr(a, state_col, "expired")
    elif (a.status == "connected" and a.webhook_subscribed_at is not None and a.token_enc  # messages come here
          and meta.mode() != "off" and (state == "pending" or last is None or last <= now - RETRY_AFTER)):
        try:
            token = decrypt_secret(a.token_enc)
        except InvalidToken:
            log.warning("a WhatsApp token cannot be read: no sync sent")
    if token is None:
        db.commit()
        return 0
    setattr(a, state_col, "sending")
    setattr(a, at_col, now)
    phone_number_id, onboarded = a.phone_number_id, a.onboarded_at
    db.commit()
    try:
        meta.client().request_sync(token, phone_number_id, sync_type)
        result = "requested"
    except meta.MetaError as exc:
        result = "unconfirmed" if exc.unclear else "failed"  # only a clear refusal is tried again
    a = _locked(db, account_id, wait=True)  # the call was made: its result must not be lost
    if a is not None and a.onboarded_at == onboarded and getattr(a, state_col) == "sending":
        setattr(a, state_col, result)
    db.commit()
    log.info("whatsapp %s sync: %s", kind, result)
    return 1


def history_declined(db: Session, payload) -> int:
    """The clinic chose not to share its chats. Only the number's id and the error codes of a history webhook are read:
    never a thread or a message."""
    declined: set[str] = set()
    entries = payload.get("entry") if isinstance(payload, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        for change in (entry.get("changes") or []) if isinstance(entry, dict) else []:
            if not isinstance(change, dict) or change.get("field") != "history":
                continue
            value = change.get("value") if isinstance(change.get("value"), dict) else {}
            info = value.get("metadata") if isinstance(value.get("metadata"), dict) else {}
            rows = value.get("history") if isinstance(value.get("history"), list) else []
            errors = [e for r in rows if isinstance(r, dict) for e in r.get("errors") or [] if isinstance(e, dict)]
            if info.get("phone_number_id") and any(e.get("code") == DECLINED_CODE for e in errors):
                declined.add(str(info["phone_number_id"]))
    changed = 0
    for phone_number_id in declined:
        a = db.scalars(select(WhatsAppAccount).where(
            WhatsAppAccount.status != "disconnected", WhatsAppAccount.coexistence.is_(True),
            WhatsAppAccount.phone_number_id == phone_number_id).with_for_update()).first()
        if a is not None and a.history_sync_state in ("sending", "requested", "unconfirmed"):
            a.history_sync_state = "declined"
            changed += 1
    db.flush()
    return changed
