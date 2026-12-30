"""One message through the server's Twilio account. Texts and WhatsApp both use it."""

from app.core.config import get_settings
from app.core.errors import ProviderError


def _never_left(exc: Exception) -> bool:
    """No connection was made, so Twilio cannot have got the message."""
    from requests.exceptions import ConnectTimeout
    from urllib3.exceptions import NewConnectionError

    reason = getattr(exc.args[0], "reason", None) if exc.args else None
    return isinstance(exc, ConnectTimeout) or isinstance(reason, NewConnectionError)


class TwilioClient:
    name = "twilio"
    PERMANENT: set[int] = set()

    def __init__(self):
        from twilio.http.http_client import TwilioHttpClient
        from twilio.rest import Client

        s = get_settings()
        self._client = Client(s.twilio_account_sid, s.twilio_auth_token, http_client=TwilioHttpClient(timeout=15))
        base = s.public_base_url.rstrip("/")
        # Twilio rejects a callback address it cannot reach (error 21609), for example http://localhost. Send one only when public.
        public = base.startswith("https://") and "localhost" not in base and "127.0.0.1" not in base
        self._callback = f"{base}/webhooks/twilio/status" if public else None

    def _create(self, **message) -> str:
        from requests.exceptions import RequestException
        from twilio.base.exceptions import TwilioRestException

        try:
            extra = {"status_callback": self._callback} if self._callback else {}
            m = self._client.messages.create(**message, **extra)
        except TwilioRestException as exc:
            # An error inside Twilio does not say whether the message was taken. Everything else is a clear no.
            raise ProviderError(f"Twilio {exc.code or exc.status}", permanent=exc.code in self.PERMANENT,
                                unconfirmed=exc.status >= 500 and exc.status != 503) from exc
        except RequestException as exc:
            raise ProviderError(f"Twilio did not answer ({type(exc).__name__})", permanent=False,
                                unconfirmed=not _never_left(exc)) from exc
        return m.sid
