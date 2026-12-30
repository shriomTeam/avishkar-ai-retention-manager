"""A keyed hash of a phone number or email address. The opt-out list stores this, not the address,
so the list can stay after a patient's data is deleted. SECRETS_KEY is the key: if it changes, the list stops matching."""

import hashlib
import hmac

from app.core.config import get_settings


def fingerprint(channel: str, address: str) -> str:
    value = address.strip().lower()
    return hmac.new(get_settings().secrets_key.encode(), f"opt-out:{channel}:{value}".encode(), hashlib.sha256).hexdigest()
