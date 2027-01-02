"""Meta's Graph API for Embedded Signup, behind one small interface, plus a mock for local testing.

Nothing here logs or returns a token. Errors carry a short code, never text from Meta.
"""

import hashlib
import hmac
from datetime import datetime, timezone

import httpx

from app.core.config import Settings, get_settings
from app.modules.whatsapp_connect import routing

MOCK_PIN = "123456"  # in mock mode only, the "PIN the number already has"


class MetaError(Exception):
    """A failed call to Meta. `code` is one of: expired_code, invalid_code, invalid_token, pin_required, failed."""

    def __init__(self, code: str, temporary: bool = False, unclear: bool = False):
        super().__init__(code)
        self.unclear = unclear  # Meta may have done what we asked: the answer got lost
        self.code = code
        self.temporary = temporary  # worth another try: Meta is down or was called too often


def _val(v: str) -> str:
    """Terraform stores an empty secret as the word "unset" (Secret Manager takes no empty value)."""
    return "" if v.strip() == "unset" else v.strip()


def mode(s: Settings | None = None) -> str:
    """off | mock | meta. "meta" without the full set of Meta settings counts as off."""
    s = s or get_settings()
    if s.whatsapp_connect_mode == "mock":
        return "mock"
    if s.whatsapp_connect_mode == "meta" and all(
        _val(v) for v in (s.meta_app_id, s.meta_app_secret, s.meta_es_config_id, s.meta_webhook_verify_token)
    ):
        return "meta"
    return "off"


def server_keys(s: Settings | None = None) -> tuple[str, str, str] | None:
    """(app id, app secret, verify token) when the server's settings hold all three. Never send one to a browser."""
    s = s or get_settings()
    keys = _val(s.meta_app_id), _val(s.meta_app_secret), _val(s.meta_webhook_verify_token)
    return keys if all(keys) else None


def check_config(s: Settings | None = None) -> None:
    """Called when the app starts. Mock mode must never run anywhere but a laptop."""
    s = s or get_settings()
    if s.whatsapp_connect_mode == "mock" and s.env != "local":
        raise RuntimeError("WHATSAPP_CONNECT_MODE=mock is only allowed when ENV=local")


def app_secret() -> str:
    s = get_settings()
    if mode(s) == "mock" and s.env == "local":
        return _val(s.meta_app_secret) or "mock-app-secret"
    return _val(s.meta_app_secret)


def verify_token() -> str:
    s = get_settings()
    if mode(s) == "mock" and s.env == "local":
        return _val(s.meta_webhook_verify_token) or "mock-verify-token"
    return _val(s.meta_webhook_verify_token)


def signature_ok(raw: bytes, header: str | None) -> bool:
    """X-Hub-Signature-256 is "sha256=" and the HMAC-SHA256 of the raw body, keyed with the app secret."""
    secret = app_secret()
    if not secret or not header or not header.startswith("sha256="):
        return False
    want = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header[7:])


class MetaClient:
    """What the connect flow asks of Meta. `token` is always a business token for one clinic."""

    def exchange_code(self, code: str) -> str: ...

    def wabas_of_token(self, token: str) -> set[str]:
        """The WhatsApp Business Accounts this token was granted."""
        ...

    def token_expires_at(self, token: str) -> datetime | None:
        """When this token stops working. None: it does not end."""
        return None

    def waba_phone_numbers(self, token: str, waba_id: str) -> list[dict]:
        """[{id, display_phone_number, verified_name}] of the numbers that belong to this account."""
        ...

    def business_id(self, token: str, waba_id: str) -> str | None: ...

    def subscribe(self, token: str, waba_id: str, phone_number_id: str) -> None:
        """Subscribe to the account and have its messages sent to this site (see routing). Done only when confirmed."""
        ...

    def unsubscribe(self, token: str, waba_id: str, phone_number_id: str, elsewhere: bool = False) -> None:
        """`elsewhere`: the account was last seen sending to our other site."""
        ...

    def register(self, token: str, phone_number_id: str, pin: str) -> None: ...

    def can_send(self, token: str, phone_number_id: str) -> str:
        """Meta's own word on whether this number may send now: AVAILABLE, LIMITED or BLOCKED."""
        ...

    def app_status(self, token: str, phone_number_id: str) -> tuple[bool, str]:
        """(does Meta say the number is on the WhatsApp Business app, its platform type)."""
        ...

    def request_sync(self, token: str, phone_number_id: str, sync_type: str) -> None:
        """Ask Meta once to sync a coexistence number. `unclear` on the error: Meta may have taken the request."""
        ...


def _digits(v: str) -> str:
    return "".join(c for c in v if c.isdigit())


class GraphClient(MetaClient):
    """The real thing. Every call has a short timeout and every failure becomes a MetaError."""

    def __init__(self, settings: Settings | None = None):
        self.s = settings or get_settings()
        self.base = f"{self.s.meta_graph_url}/{self.s.meta_graph_version}"
        self._debugged: dict[str, dict] = {}

    def _call(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        params: dict | None = None,
        json: dict | None = None,
    ) -> dict:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if token:  # proves the call comes from our server. Needed when the Meta app requires the app secret
            proof = hmac.new(_val(self.s.meta_app_secret).encode(), token.encode(), hashlib.sha256).hexdigest()
            params = {**(params or {}), "appsecret_proof": proof}
        try:
            r = httpx.request(
                method, f"{self.base}/{path}", params=params, json=json, headers=headers, timeout=15
            )
        except httpx.HTTPError as exc:  # without a connection nothing reached Meta; after that we cannot know
            never_left = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout))
            raise MetaError("failed", temporary=True, unclear=not never_left) from None
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code < 400:
            return body if isinstance(body, dict) else {}
        err = body.get("error", {}) if isinstance(body, dict) else {}
        raise MetaError(
            self._code(err, r.status_code),
            temporary=r.status_code >= 500 or err.get("code") in routing.TEMPORARY,
            unclear=r.status_code >= 500 and err.get("code") not in routing.TEMPORARY,
        )

    @staticmethod
    def _code(err: dict, status: int) -> str:
        code = err.get("code")
        if code == 190 or status == 401:
            return "invalid_token"
        if code == 133005:  # two-step verification PIN mismatch
            return "pin_required"
        return "failed"

    def exchange_code(self, code: str) -> str:
        s = self.s
        try:
            r = httpx.get(
                f"{self.base}/oauth/access_token",
                timeout=15,
                params={
                    "client_id": _val(s.meta_app_id),
                    "client_secret": _val(s.meta_app_secret),
                    "code": code,
                },
            )
        except httpx.HTTPError:
            raise MetaError("failed") from None
        try:
            body = r.json()
        except ValueError:
            body = {}
        token = body.get("access_token") if isinstance(body, dict) else None
        if r.status_code < 400 and token:
            return str(token)
        err = body.get("error", {}) if isinstance(body, dict) else {}
        # Meta answers an old or used code with OAuthException code 100 and a message about the code.
        text = str(err.get("message", "")).lower()
        raise MetaError("expired_code" if "expired" in text or "used" in text else "invalid_code")

    def _debug(self, token: str) -> dict:
        """What Meta says about a token. Asked once for each client, which lives as long as one request."""
        if token not in self._debugged:
            s = self.s
            app = f"{_val(s.meta_app_id)}|{_val(s.meta_app_secret)}"
            body = self._call("GET", "debug_token", params={"input_token": token, "access_token": app})
            data = body.get("data") or {}
            if not data.get("is_valid", False):
                raise MetaError("invalid_token")
            self._debugged[token] = data
        return self._debugged[token]

    def token_expires_at(self, token: str) -> datetime | None:
        ends = self._debug(token).get("expires_at") or 0  # 0: never
        return datetime.fromtimestamp(int(ends), timezone.utc) if ends else None

    def wabas_of_token(self, token: str) -> set[str]:
        data = self._debug(token)
        ids: set[str] = set()
        for scope in data.get("granular_scopes", []) or []:
            if scope.get("scope") in ("whatsapp_business_management", "whatsapp_business_messaging"):
                ids.update(str(i) for i in scope.get("target_ids", []) or [])
        return ids

    def waba_phone_numbers(self, token: str, waba_id: str) -> list[dict]:
        body = self._call(
            "GET",
            f"{waba_id}/phone_numbers",
            token=token,
            params={"fields": "id,display_phone_number,verified_name", "limit": 100},
        )
        return [d for d in body.get("data", []) if isinstance(d, dict) and d.get("id")]

    def business_id(self, token: str, waba_id: str) -> str | None:
        try:
            body = self._call("GET", waba_id, token=token, params={"fields": "owner_business_info"})
        except MetaError:
            return None  # optional
        info = body.get("owner_business_info") or {}
        return str(info["id"]) if info.get("id") else None

    def _for(self, token: str) -> routing.Call:
        return lambda method, path, params=None, body=None: self._call(
            method, path, token=token, params=params, json=body
        )

    def subscribe(self, token: str, waba_id: str, phone_number_id: str) -> None:
        url = routing.callback_url(self.s.public_base_url)
        try:
            routing.point_here(
                self._for(token), waba_id, phone_number_id, url, _val(self.s.meta_webhook_verify_token),
                _val(self.s.meta_app_id),
            )
        except routing.WebhookNotOurs:
            raise MetaError("failed") from None

    def unsubscribe(self, token: str, waba_id: str, phone_number_id: str, elsewhere: bool = False) -> None:
        call, url = self._for(token), routing.callback_url(self.s.public_base_url)
        try:
            elsewhere = routing.read(call, phone_number_id)[0] not in (None, url)
        except MetaError:
            pass  # unreadable: go by what was seen last
        if elsewhere:
            return  # the account belongs to our other site: leave its subscription alone
        self._call("DELETE", f"{waba_id}/subscribed_apps", token=token)

    def register(self, token: str, phone_number_id: str, pin: str) -> None:
        self._call(
            "POST",
            f"{phone_number_id}/register",
            token=token,
            json={"messaging_product": "whatsapp", "pin": pin},
        )

    def can_send(self, token: str, phone_number_id: str) -> str:
        body = self._call("GET", phone_number_id, token=token, params={"fields": "health_status"})
        status = (body.get("health_status") or {}).get("can_send_message")
        if status not in ("AVAILABLE", "LIMITED", "BLOCKED"):
            raise MetaError("failed")  # an answer we cannot read is not a yes
        return status

    def app_status(self, token: str, phone_number_id: str) -> tuple[bool, str]:
        body = self._call("GET", phone_number_id, token=token, params={"fields": "is_on_biz_app,platform_type"})
        return body.get("is_on_biz_app") is True, str(body.get("platform_type") or "")

    def request_sync(self, token: str, phone_number_id: str, sync_type: str) -> None:
        body = self._call(
            "POST",
            f"{phone_number_id}/smb_app_data",
            token=token,
            json={"messaging_product": "whatsapp", "sync_type": sync_type},
        )
        if not body.get("request_id"):
            raise MetaError("failed", unclear=True)


class MockClient(MetaClient):
    """A pretend Meta for a laptop. The code decides what happens:

    mock-ok · mock-expired · mock-invalid · mock-revoked (Meta says the token is no good) · mock-no-access (token lacks the account) · mock-wrong-account
    (number is not on the account) · mock-subscribe-fails · mock-register-fails (these two fail once, then work)
    · mock-pin-needed (the number has its own PIN: register works only with 123456)
    · mock-blocked (Meta says the number cannot send, so it is never shown as connected).
    A number that is on the WhatsApp Business app: mock-coex · mock-coex-sync-fails (each sync is refused once)
    · mock-coex-sync-timeout (no answer to a sync) · mock-coex-sync-down (every sync is refused).
    """

    _failed: set[str] = set()

    def exchange_code(self, code: str) -> str:
        if code == "mock-expired":
            raise MetaError("expired_code")
        if not code.startswith("mock-") or code == "mock-invalid":
            raise MetaError("invalid_code")
        return f"mock-token:{code}"

    def _scenario(self, token: str) -> str:
        return token.split(":", 1)[1] if ":" in token else ""

    def wabas_of_token(self, token: str) -> set[str]:
        if self._scenario(token) == "mock-revoked":
            raise MetaError("invalid_token")
        if self._scenario(token) == "mock-no-access":
            return set()
        return {f"mock-waba-{n}" for n in range(1, 10)}

    def waba_phone_numbers(self, token: str, waba_id: str) -> list[dict]:
        n = waba_id.rsplit("-", 1)[-1]
        if self._scenario(token) == "mock-wrong-account":
            return [
                {
                    "id": "mock-phone-other",
                    "display_phone_number": "+1 555 000 0000",
                    "verified_name": "Other",
                }
            ]
        return [
            {
                "id": f"mock-phone-{n}",
                "display_phone_number": f"+1 555 010 {int(n) % 10:04d}",
                "verified_name": "Mock Clinic",
            }
        ]

    def business_id(self, token: str, waba_id: str) -> str | None:
        return "mock-business-1"

    def _once(self, token: str, step: str, scenario: str) -> None:
        key = f"{step}:{token}"
        if self._scenario(token) == scenario and key not in self._failed:
            self._failed.add(key)
            raise MetaError("failed")

    def subscribe(self, token: str, waba_id: str, phone_number_id: str) -> None:
        self._once(token, "subscribe", "mock-subscribe-fails")

    def unsubscribe(self, token: str, waba_id: str, phone_number_id: str, elsewhere: bool = False) -> None:
        return None

    def register(self, token: str, phone_number_id: str, pin: str) -> None:
        self._once(token, "register", "mock-register-fails")
        if self._scenario(token) == "mock-pin-needed" and pin != MOCK_PIN:
            raise MetaError("pin_required")

    def can_send(self, token: str, phone_number_id: str) -> str:
        return "BLOCKED" if self._scenario(token) == "mock-blocked" else "AVAILABLE"

    def app_status(self, token: str, phone_number_id: str) -> tuple[bool, str]:
        return self._scenario(token).startswith("mock-coex"), "CLOUD_API"

    def request_sync(self, token: str, phone_number_id: str, sync_type: str) -> None:
        scenario = self._scenario(token)
        if scenario == "mock-coex-sync-timeout":
            raise MetaError("failed", temporary=True, unclear=True)
        if scenario == "mock-coex-sync-down":
            raise MetaError("failed", temporary=True)
        self._once(token, sync_type, "mock-coex-sync-fails")


_override: MetaClient | None = None


def set_client(client: MetaClient | None) -> None:
    """Tests put a scripted client here."""
    global _override
    _override = client


def client() -> MetaClient:
    if _override is not None:
        return _override
    s = get_settings()
    m = mode(s)
    if m == "mock":
        check_config(s)  # belt and braces: never a mock outside a laptop
        return MockClient()
    if m == "meta":
        return GraphClient(s)
    raise MetaError("failed")
