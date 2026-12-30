"""One message through the server's Twilio account. Texts and WhatsApp both use it."""

from app.core.config import get_settings
from app.core.errors import ProviderError


class TwilioClient:
    name = "twilio"
    PERMANENT: set[int] = set()

    def __init__(self):
        from twilio.rest import Client

        s = get_settings()
        self._client = Client(s.twilio_account_sid, s.twilio_auth_token)
        base = s.public_base_url.rstrip("/")
        # Twilio rejects a callback address it cannot reach (error 21609), for example http://localhost. Send one only when public.
        public = base.startswith("https://") and "localhost" not in base and "127.0.0.1" not in base
        self._callback = f"{base}/webhooks/twilio/status" if public else None

    def _create(self, **message) -> str:
        from twilio.base.exceptions import TwilioRestException

        try:
            extra = {"status_callback": self._callback} if self._callback else {}
            m = self._client.messages.create(**message, **extra)
        except TwilioRestException as exc:
            raise ProviderError(f"Twilio {exc.code}", permanent=exc.code in self.PERMANENT) from exc
        return m.sid
