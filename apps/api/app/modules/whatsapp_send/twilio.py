"""WhatsApp through Twilio: the server's Twilio account, its senders, and its Content API for Meta's approvals."""

import json
import logging

import httpx

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.core.twilio_client import TwilioClient
from app.modules.whatsapp_send.base import STATUSES, Answer, ContentError, category_of, variables

log = logging.getLogger(__name__)
CONTENT = "https://content.twilio.com/v1/Content"


class _Messages(TwilioClient):
    # bad To number, unsubscribed, bad template or details, unknown sender or recipient, outside the 24 hours, patient
    # blocked or limited by Meta, template rejected, paused or disabled, marketing not allowed for this person
    PERMANENT = {21211, 21610, 21655, 21656, 63003, 63007, 63013, 63016, 63024, 63032, 63033, 63040, 63041, 63042, 63049}


def _call(method: str, path: str, body: dict | None = None) -> dict:
    s = get_settings()
    if not (s.twilio_account_sid and s.twilio_auth_token):
        raise ContentError("The Twilio keys are not set on this server")
    try:
        r = httpx.request(method, f"{CONTENT}{path}", json=body, auth=(s.twilio_account_sid, s.twilio_auth_token), timeout=15)
        data = r.json() if r.content else {}
    except (httpx.HTTPError, ValueError) as exc:
        raise ContentError(f"Twilio could not be reached ({type(exc).__name__})") from exc
    if r.status_code >= 400:
        raise ContentError(f"Twilio said: {str(data.get('message') or r.status_code)[:200]}")
    return data


def _read(approval: dict) -> Answer:
    status = str(approval.get("status") or "").lower()
    return Answer(status if status in STATUSES else "pending", str(approval.get("rejection_reason") or "")[:300] or None,
                  category_of(approval.get("category")))


class TwilioGateway:
    name = account = "twilio"

    def __init__(self, *_):
        s = get_settings()
        self.live = bool(s.twilio_account_sid and s.twilio_auth_token)

    def send(self, to: str, from_number: str | None, *, body: str = "", content: tuple[str, dict[str, str]] | None = None,
             ref: str = "") -> str:
        if not from_number:
            raise ProviderError("Clinic has no WhatsApp sender", permanent=True)
        message: dict = {"to": f"whatsapp:{to}", "from_": f"whatsapp:{from_number}"}
        if content:
            message |= {"content_sid": content[0], "content_variables": json.dumps(content[1], ensure_ascii=False)}
            if service := get_settings().twilio_messaging_service_sid:  # Twilio asks for one with approved messages
                message["messaging_service_sid"] = service
        else:
            message["body"] = body
        return _Messages()._create(**message)

    def create_wording(self, *, name: str, language: str, text: str, samples: list[str], category: str = "marketing") -> str:
        return _call("POST", "", {"friendly_name": name, "language": language, "variables": variables(samples),
                                  "types": {"twilio/text": {"body": text}}})["sid"]

    def ask(self, ref: str, name: str, category: str = "marketing") -> Answer:
        known = _call("GET", f"/{ref}/ApprovalRequests").get("whatsapp") or {}
        if str(known.get("status") or "unsubmitted").lower() != "unsubmitted":
            return _read(known)
        # The end of the id keeps the name free when a clinic comes back to Twilio: Meta does not take the same name twice.
        return _read(_call("POST", f"/{ref}/ApprovalRequests/whatsapp", {"name": f"{name}_{ref[-6:].lower()}", "category": category.upper()}))

    def check(self, ref: str) -> Answer:
        return _read(_call("GET", f"/{ref}/ApprovalRequests").get("whatsapp") or {})

    def knows_number(self, number: str) -> bool | None:
        s = get_settings()
        try:
            r = httpx.get("https://messaging.twilio.com/v2/Channels/Senders", params={"Channel": "whatsapp", "PageSize": 200},
                          auth=(s.twilio_account_sid, s.twilio_auth_token), timeout=15)
            r.raise_for_status()
            return any(x["sender_id"] == f"whatsapp:{number}" for x in r.json()["senders"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log.warning("could not read the WhatsApp senders: %s", type(exc).__name__)
            return None
