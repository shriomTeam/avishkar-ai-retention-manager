"""Twilio phone numbers for sending: list the ones a clinic may use, search for new ones, buy one.

One Twilio account serves all clinics. A clinic sees only numbers meant for clinics (friendly name starts with
TWILIO_POOL_PREFIX, default "retention") and numbers it buys in the app. Buying a number costs money every month,
so the API asks for an explicit confirmation and the router writes an audit event.

The incoming-message webhook is set on every number the app takes or buys, when the server has a public HTTPS address.
"""

import logging
import re

import httpx
from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

from app.core.config import get_settings

log = logging.getLogger(__name__)


class TwilioUnavailable(Exception):
    """Twilio is not turned on in this environment."""


class NumberError(Exception):
    """A rule about numbers was broken. The message is safe to show to the user."""


def enabled() -> bool:
    s = get_settings()
    return s.sms_provider == "twilio" and bool(s.twilio_account_sid and s.twilio_auth_token)


def _client() -> Client:
    if not enabled():
        raise TwilioUnavailable("Twilio is not turned on. Set SMS_PROVIDER=twilio and the Twilio keys on the server.")
    s = get_settings()
    return Client(s.twilio_account_sid, s.twilio_auth_token)


def account_info() -> dict | None:
    try:
        a = _client().api.accounts(get_settings().twilio_account_sid).fetch()
        return {"status": a.status, "type": a.type}  # type is Trial or Full
    except (TwilioUnavailable, TwilioRestException):
        return None


def owns_number(number: str) -> bool | None:
    """Is this number in our Twilio account? None when we cannot tell."""
    try:
        return any(n.phone_number == number for n in _client().incoming_phone_numbers.list(limit=200))
    except (TwilioUnavailable, TwilioRestException):
        return None


def owns_whatsapp_sender(number: str) -> bool | None:
    """Is this number registered as a WhatsApp sender in our Twilio account? None when we cannot tell."""
    s = get_settings()
    try:
        r = httpx.get("https://messaging.twilio.com/v2/Channels/Senders", params={"Channel": "whatsapp", "PageSize": 200},
                      auth=(s.twilio_account_sid, s.twilio_auth_token), timeout=15)
        r.raise_for_status()
        return any(x["sender_id"] == f"whatsapp:{number}" for x in r.json()["senders"])
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        log.warning("could not read the WhatsApp senders: %s", type(exc).__name__)
        return None


def _in_pool(friendly_name: str | None) -> bool:
    prefix = get_settings().twilio_pool_prefix
    return prefix == "*" or (friendly_name or "").lower().startswith(prefix.lower())


def list_pool_numbers() -> list[dict]:
    """Numbers in the Twilio account that clinics may take."""
    out = []
    for n in _client().incoming_phone_numbers.list(limit=200):
        if n.capabilities.get("sms") and _in_pool(n.friendly_name):
            out.append({"sid": n.sid, "number": n.phone_number, "label": n.friendly_name})
    return out


def search_available(area_code: str, limit: int = 10) -> list[dict]:
    if not re.fullmatch(r"\d{3}", area_code or ""):
        raise NumberError("Enter a 3-digit US area code, for example 602")
    try:
        found = _client().available_phone_numbers("US").local.list(area_code=int(area_code), sms_enabled=True, limit=limit)
    except TwilioRestException as exc:
        raise NumberError(f"Twilio could not search numbers ({exc.code})") from exc
    return [{"number": n.phone_number, "locality": n.locality, "region": n.region} for n in found]


def monthly_price() -> float | None:
    """What Twilio charges each month for a US local number, from Twilio's own price list."""
    try:
        data = _client().pricing.v1.phone_numbers.countries("US").fetch()
        for p in data.phone_number_prices:
            if p.get("number_type") == "local":
                return float(p.get("current_price") or p.get("base_price"))
    except (TwilioRestException, TypeError, ValueError):
        pass
    return None


def inbound_webhook_url() -> str | None:
    """Where Twilio sends a patient's reply. None when this server has no public HTTPS address (for example on a laptop)."""
    base = get_settings().public_base_url.rstrip("/")
    if not base.startswith("https://") or "localhost" in base or "127.0.0.1" in base:
        return None
    return f"{base}/webhooks/twilio/sms"


def _prepare(sid: str, label: str) -> dict:
    """Name the number for the clinic and point its incoming-message webhook at this app, so patient replies reach us.
    Add it to the A2P Messaging Service when one is set (US carrier rule)."""
    c, s = _client(), get_settings()
    hook = inbound_webhook_url()
    if hook is None:
        log.warning("no public https address: the number gets no incoming-message webhook")
    extra = {"sms_url": hook, "sms_method": "POST"} if hook else {}
    n = c.incoming_phone_numbers(sid).update(friendly_name=f"retention: {label}"[:64], **extra)
    service_ok = None
    if s.twilio_messaging_service_sid:
        try:
            c.messaging.v1.services(s.twilio_messaging_service_sid).phone_numbers.create(phone_number_sid=sid)
            service_ok = True
        except TwilioRestException as exc:  # for example the number is already in the service
            log.warning("could not add number to the messaging service: %s", exc.code)
            service_ok = exc.code in (21710, 21712)
    return {"sid": n.sid, "number": n.phone_number, "messaging_service": service_ok, "webhook": bool(hook)}


def take_pool_number(sid: str, label: str) -> dict:
    """A clinic takes a number that already exists in the account."""
    if not any(n["sid"] == sid for n in list_pool_numbers()):
        raise NumberError("That number is not available for clinics")
    return _prepare(sid, label)


def buy_number(number: str, label: str) -> dict:
    if not re.fullmatch(r"\+1\d{10}", number or ""):
        raise NumberError("Only US numbers can be bought here")
    try:
        n = _client().incoming_phone_numbers.create(phone_number=number, friendly_name=f"retention: {label}"[:64])
    except TwilioRestException as exc:
        raise NumberError(f"Twilio could not buy this number ({exc.code}). It may have been taken. Search again.") from exc
    return _prepare(n.sid, label)


def _find(number: str):
    found = _client().incoming_phone_numbers.list(phone_number=number, limit=1)
    return found[0] if found else None


def can_release(number: str) -> bool | None:
    """Only numbers meant for clinics (same name rule as the pool) may be released from the app.
    Other numbers, for example the main office line, are never touched. None when we cannot tell."""
    try:
        n = _find(number)
    except (TwilioUnavailable, TwilioRestException):
        return None
    return bool(n and _in_pool(n.friendly_name))


def release_number(number: str) -> None:
    """Give the number back to Twilio. This cannot be undone: the number is gone and the monthly charge stops."""
    try:
        n = _find(number)
        if n is None:
            raise NumberError("This number is not in your Twilio account")
        if not _in_pool(n.friendly_name):
            raise NumberError("This number is not managed by the app. Release it in Twilio.")
        n.delete()
    except TwilioRestException as exc:
        raise NumberError(f"Twilio could not release this number ({exc.code})") from exc
