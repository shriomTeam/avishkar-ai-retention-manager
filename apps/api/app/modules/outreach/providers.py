"""SMS and email providers. Mock providers log only (no body), so local runs are safe."""

import logging
import uuid
from typing import Protocol

from app.core.config import get_settings

log = logging.getLogger(__name__)


class ProviderError(Exception):
    def __init__(self, message: str, permanent: bool):
        super().__init__(message)
        self.permanent = permanent  # permanent: do not retry (bad number, unsubscribed)


class SmsProvider(Protocol):
    name: str

    def send(self, to: str, body: str, from_number: str | None) -> str: ...


class EmailProvider(Protocol):
    name: str

    def send(self, to: str, subject: str, body: str, from_name: str, from_email: str | None = None, *,
             html: str | None = None, headers: dict[str, str] | None = None, own_unsubscribe: bool = False) -> str: ...
    # html: an HTML version next to the text. headers: extra mail headers (List-Unsubscribe).
    # own_unsubscribe: the message carries its own unsubscribe link, so the provider adds none.


class MockSms:
    name = "mock"

    def send(self, to: str, body: str, from_number: str | None) -> str:
        log.info("MOCK SMS to ***%s (%d chars)", to[-4:], len(body))
        return f"mock-{uuid.uuid4()}"


class MockEmail:
    name = "mock"

    def send(self, to: str, subject: str, body: str, from_name: str, from_email: str | None = None, *,
             html: str | None = None, headers: dict[str, str] | None = None, own_unsubscribe: bool = False) -> str:
        log.info("MOCK EMAIL to ***@%s (%d chars)", to.split("@")[-1], len(body))
        return f"mock-{uuid.uuid4()}"


class TwilioSms:
    name = "twilio"
    PERMANENT = {21211, 21610, 21614, 21408, 21612, 21606, 21603}  # bad To number, unsubscribed, not mobile, region, cannot route, bad From number

    def __init__(self):
        from twilio.rest import Client

        s = get_settings()
        self._client = Client(s.twilio_account_sid, s.twilio_auth_token)
        base = s.public_base_url.rstrip("/")
        # Twilio rejects a callback address it cannot reach (error 21609), for example http://localhost. Send one only when public.
        public = base.startswith("https://") and "localhost" not in base and "127.0.0.1" not in base
        self._callback = f"{base}/webhooks/twilio/status" if public else None

    def send(self, to: str, body: str, from_number: str | None) -> str:
        from twilio.base.exceptions import TwilioRestException

        if not from_number:
            raise ProviderError("Clinic has no SMS sender number", permanent=True)
        try:
            extra = {"status_callback": self._callback} if self._callback else {}
            m = self._client.messages.create(to=to, from_=from_number, body=body, **extra)
        except TwilioRestException as exc:
            raise ProviderError(f"Twilio {exc.code}", permanent=exc.code in self.PERMANENT) from exc
        return m.sid


class SendGridEmail:
    name = "sendgrid"

    def __init__(self):
        from sendgrid import SendGridAPIClient

        s = get_settings()
        self._client = SendGridAPIClient(s.sendgrid_api_key)
        self._from = s.sendgrid_from_email

    def send(self, to: str, subject: str, body: str, from_name: str, from_email: str | None = None, *,
             html: str | None = None, headers: dict[str, str] | None = None, own_unsubscribe: bool = False) -> str:
        from sendgrid.helpers.mail import Header, Mail, SubscriptionTracking, TrackingSettings

        mail = Mail(from_email=(from_email or self._from, from_name), to_emails=to, subject=subject,
                    plain_text_content=body, html_content=html)
        for k, v in (headers or {}).items():
            mail.add_header(Header(k, v))
        # Our own link replaces SendGrid's footer. Their unsubscribe event (webhook) still opts the patient out.
        mail.tracking_settings = TrackingSettings(subscription_tracking=SubscriptionTracking(enable=not own_unsubscribe))
        resp = self._client.send(mail)
        if resp.status_code >= 400:
            raise ProviderError(f"SendGrid {resp.status_code}", permanent=resp.status_code in (400, 401, 403))
        return resp.headers.get("X-Message-Id", "")


def get_sms_provider() -> SmsProvider:
    return TwilioSms() if get_settings().sms_provider == "twilio" else MockSms()


def get_email_provider() -> EmailProvider:
    return SendGridEmail() if get_settings().email_provider == "sendgrid" else MockEmail()
