"""Reusable parts of the WebhookReceiver pipe.

How a webhook is trusted (two layers, both handled here once for every platform):
1. The URL carries a random per-connection token (`/webhooks/pms/<token>`). Only the clinic's platform admin
   ever sees it. The router finds the connection by this token, so an unknown token is rejected before parsing.
2. If the platform signs requests and the clinic gave us the signing secret, `verify()` checks an HMAC of the
   raw body as well. Platforms that do not sign rely on layer 1.
"""

import base64
import hashlib
import hmac
import json
from collections.abc import Mapping

from app.modules.connectors.base import CanonicalEvent, WebhookAuthError


def _lower(headers: Mapping[str, str]) -> dict[str, str]:
    return {k.lower(): v for k, v in headers.items()}


def hmac_matches(secret: str, body: bytes, signature: str, algo: str = "sha256") -> bool:
    """Accept hex or base64 signatures, with or without a `sha256=` prefix."""
    if not secret or not signature:
        return False
    sig = signature.split("=", 1)[1] if "=" in signature[:10] else signature
    digest = hmac.new(secret.encode(), body, getattr(hashlib, algo)).digest()
    candidates = (digest.hex(), base64.b64encode(digest).decode())
    return any(hmac.compare_digest(sig.strip(), c) for c in candidates)


class BaseWebhookReceiver:
    """Subclass and implement `parse_payload`. Signature and dedupe come for free."""

    provider = "generic"
    signature_header: str | None = None  # e.g. "x-signature"; None = platform does not sign
    event_id_keys: tuple[str, ...] = ("event_id", "id")
    event_type_keys: tuple[str, ...] = ("event_type", "type", "event")

    def __init__(self, signing_secret: str | None = None, signature_header: str | None = None):
        self.signing_secret = signing_secret or None
        if signature_header:
            self.signature_header = signature_header

    # ----- WebhookReceiver contract -----

    def verify(self, headers: Mapping[str, str], body: bytes) -> None:
        if not self.signing_secret:
            return  # trust comes from the URL token
        h = _lower(headers)
        sig = h.get((self.signature_header or "x-signature").lower(), "")
        if not hmac_matches(self.signing_secret, body, sig):
            raise WebhookAuthError("bad webhook signature")

    def event_id(self, headers: Mapping[str, str], body: bytes) -> str:
        data = self._json(body)
        for k in self.event_id_keys:
            if isinstance(data, dict) and data.get(k):
                return f"{self.provider}:{data[k]}"
        return f"{self.provider}:sha256:{hashlib.sha256(body).hexdigest()}"

    def parse(self, headers: Mapping[str, str], body: bytes) -> tuple[str, list[CanonicalEvent]]:
        data = self._json(body)
        if not isinstance(data, dict):
            return "invalid", []
        event_type = next((str(data[k]) for k in self.event_type_keys if data.get(k)), "unknown")
        return event_type, self.parse_payload(event_type, data)

    # ----- for subclasses -----

    def parse_payload(self, event_type: str, data: dict) -> list[CanonicalEvent]:
        raise NotImplementedError

    @staticmethod
    def _json(body: bytes):
        try:
            return json.loads(body or b"null")
        except ValueError:
            return None
