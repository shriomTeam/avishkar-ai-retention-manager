"""Meta's approval of WhatsApp wording, through Twilio's Content API.

WhatsApp only delivers a message the clinic starts when Meta has approved its exact wording. So a WhatsApp message is
approved twice: by a platform admin, then by Meta. What we register holds numbered places instead of the patient's
details. No patient data is part of it: the samples are made up.
"""

import logging
import re
import uuid

import httpx

from app.core.config import get_settings
from app.core.message_rules import OPT_OUT_LINES

log = logging.getLogger(__name__)
CONTENT = "https://content.twilio.com/v1/Content"
_SLOT = re.compile(r"\{([a-z_]+)\}")
TEST = "mock-"  # how an id starts that was made in test mode
STATUSES = ("approved", "rejected", "paused", "disabled")  # Twilio's other ones (received, pending ...) all mean: wait


class ContentError(Exception):
    """Twilio did not take the request. The text is short and safe to show to an admin."""


def live() -> bool:
    s = get_settings()
    return s.whatsapp_provider == "twilio" and bool(s.twilio_account_sid and s.twilio_auth_token)


def pretended(sid: str | None) -> bool:
    """Approved in test mode only. Meta never saw it, so it cannot be sent once WhatsApp is switched on."""
    return live() and (sid or "").startswith(TEST)


def slots_in_order(text: str) -> list[str]:
    """Every place in the text, one by one. A detail used twice is two places: Meta wants 1, 2, 3 without gaps."""
    return _SLOT.findall(text)


def numbered(text: str) -> str:
    """{first_name} ... {clinic_name} -> {{1}} ... {{2}}"""
    n = iter(range(1, 100))
    return _SLOT.sub(lambda m: f"{{{{{next(n)}}}}}", text)


def variables(values: list[str]) -> dict[str, str]:
    return {str(i): v for i, v in enumerate(values, 1)}


def _call(method: str, path: str, body: dict | None = None) -> dict:
    s = get_settings()
    try:
        r = httpx.request(method, f"{CONTENT}{path}", json=body, auth=(s.twilio_account_sid, s.twilio_auth_token), timeout=15)
        data = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as exc:
        raise ContentError(f"Twilio could not be reached ({type(exc).__name__})") from exc
    if r.status_code >= 400:
        raise ContentError(f"Twilio said: {str(data.get('message') or r.status_code)[:200]}")
    return data


def _read(approval: dict) -> tuple[str, str | None]:
    status = str(approval.get("status") or "").lower()
    return (status if status in STATUSES else "pending"), (str(approval.get("rejection_reason") or "")[:300] or None)


def create(*, name: str, language: str, text: str, samples: list[str]) -> str:
    """Save the wording at Twilio. Returns its id. The opt-out line is part of it, so no message can go out without."""
    if not live():
        return f"{TEST}{uuid.uuid4().hex}"
    out = _call("POST", "", {
        "friendly_name": name, "language": language, "variables": variables(samples),
        "types": {"twilio/text": {"body": numbered(text) + OPT_OUT_LINES[language]}}})
    return out["sid"]


def ask(sid: str, name: str) -> tuple[str, str | None]:
    """Send the wording to Meta. Safe to repeat: when it was sent before, the answer so far is read instead."""
    if not live():
        return "approved", None  # test mode: nothing is delivered either
    known = _call("GET", f"/{sid}/ApprovalRequests").get("whatsapp") or {}
    if str(known.get("status") or "unsubmitted").lower() != "unsubmitted":
        return _read(known)
    # Everything this app starts invites the patient back, which Meta counts as marketing.
    return _read(_call("POST", f"/{sid}/ApprovalRequests/whatsapp", {"name": name, "category": "MARKETING"}))


def check(sid: str) -> tuple[str, str | None]:
    """What Meta says now."""
    if not live():
        return "approved", None
    return _read(_call("GET", f"/{sid}/ApprovalRequests").get("whatsapp") or {})
