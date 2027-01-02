"""WhatsApp straight from Meta (Cloud API). One Meta app serves all clinics; each clinic has its own WhatsApp account,
number and access token (see service.py for where the keys come from).

Formats: https://developers.facebook.com/documentation/business-messaging/whatsapp/
"""

import hashlib
import hmac
import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import httpx

from app.core.config import get_settings
from app.core.errors import ProviderError
from app.modules.whatsapp_connect import routing
from app.modules.whatsapp_send.base import (
    STATUSES,
    Answer,
    ContentError,
    ContentGone,
    Event,
    SetupError,
    category_of,
)

log = logging.getLogger(__name__)
SCOPES = ("whatsapp_business_messaging", "whatsapp_business_management")
# What the app must be subscribed to in Meta (the admin page shows this list).
WEBHOOK_FIELDS = ("messages", "smb_message_echoes", "message_template_status_update", "account_update")
DISCARDED_FIELDS = ("history", "smb_app_state_sync")  # old chats and the phone's contacts (coexistence)
TEMPORARY = routing.TEMPORARY  # worth another try. Everything else fails the same way again.
TOKEN_REFUSED = (0, 190)  # the access token ended, was taken back, or is not valid
WORDS = {  # what an admin can do about it
    0: "The access token does not work any more. Enter a new one.",
    190: "The access token does not work any more. Enter a new one.",
    10: "The access token lacks a permission. It needs " + " and ".join(SCOPES) + ".",
    200: "The access token lacks a permission. It needs " + " and ".join(SCOPES) + ".",
    131026: "This phone cannot get the message. Check that it uses WhatsApp.",
    131030: "This phone is not on the test number's list. Add it in the Meta app: WhatsApp > API Setup > To.",
    131037: "Meta has not approved the display name of this number yet.",
    131042: "Meta wants a payment method on the clinic's WhatsApp account.",
    131047: "More than 24 hours since this person wrote. Only an approved message may be sent.",
    131049: "Meta did not deliver this marketing message, to protect the person from too many.",
    131050: "This person turned off marketing messages from this business in WhatsApp.",
    133005: "The two-step verification PIN is not this number's PIN.",
    133010: "This number is not registered for the Cloud API yet.",
    133016: "Too many registration tries for this number. Wait 72 hours.",
}
_ANSWER = {"APPROVED": "approved", "REINSTATED": "approved", "REJECTED": "rejected", "PAUSED": "paused", "DISABLED": "disabled",
           "DELETED": "disabled", "PENDING_DELETION": "disabled", "LOCKED": "disabled", "ARCHIVED": "disabled",
           "PENDING": "pending", "IN_APPEAL": "pending"}
ALREADY_THERE = 2388024  # a wording with this name and language exists


class GraphError(Exception):
    """Meta said no (`code`), or could not be reached (no code)."""

    def __init__(self, code: int | None, message: str, subcode: int | None = None, temporary: bool = False, unclear: bool = False):
        super().__init__(message)
        self.code, self.subcode, self.temporary = code, subcode, temporary
        self.unclear = unclear  # Meta may have done what we asked: the answer got lost, or says nothing we can read

    def words(self) -> str:
        if self.code is None:
            return f"Meta could not be reached ({self})"
        return f"{WORDS.get(self.code) or 'Meta said: ' + str(self)[:200]} (Meta {self.code})"


def call(method: str, path: str, token: str, *, app_secret: str = "", params: dict | None = None, body: dict | None = None) -> dict:
    params = dict(params or {})
    if app_secret:  # proves that the call comes from our server, not from someone who found the token
        params["appsecret_proof"] = hmac.new(app_secret.encode(), token.encode(), hashlib.sha256).hexdigest()
    try:
        r = httpx.request(method, f"{get_settings().meta_graph_url}/{get_settings().meta_graph_version}/{path}", params=params, json=body,
                          headers={"Authorization": f"Bearer {token}"}, timeout=15)
    except httpx.HTTPError as exc:  # without a connection nothing reached Meta; after that we cannot know
        never_left = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.UnsupportedProtocol))
        raise GraphError(None, type(exc).__name__, temporary=True, unclear=not never_left) from None  # its address may hold a token
    try:
        data = r.json() if r.content else {}
    except ValueError:
        data = {}
        if r.status_code < 400:
            raise GraphError(None, "an answer we cannot read", temporary=True, unclear=True) from None
    if r.status_code >= 400 or "error" in data:
        e = data.get("error") if isinstance(data.get("error"), dict) else {}
        code = e.get("code") if isinstance(e.get("code"), int) else r.status_code
        text = e.get("error_user_msg") or e.get("message") or f"error {r.status_code}"
        # With an error of its own Meta says that it did not take the request. A bare 502 or 504 comes from a machine in between.
        raise GraphError(code, str(text), e.get("error_subcode"), temporary=code in TEMPORARY or r.status_code >= 500,
                         unclear=r.status_code >= 500 and code not in TEMPORARY)
    return data


def plus(number: str | None) -> str:
    """Meta writes 33612345678, we write +33612345678."""
    digits = re.sub(r"\D", "", number or "")
    return f"+{digits}" if digits else ""


class MetaGateway:
    name = "meta"
    live = True

    def __init__(self, waba_id: str, phone_number_id: str, number: str | None, app_secret: str, token: str,
                 on_token_refused: Callable[[], None] = lambda: None):
        self._waba, self._sender, self._number = waba_id, phone_number_id, number
        self._secret, self._token, self._on_token_refused = app_secret, token, on_token_refused
        self.account = f"meta:{self._waba}"

    def _call(self, method: str, path: str, **kw) -> dict:
        try:
            if not self._token:
                raise GraphError(190, "no access token")
            return call(method, path, self._token, app_secret=self._secret, **kw)
        except GraphError as exc:
            if exc.code in TOKEN_REFUSED:
                self._on_token_refused()
            raise

    # ---------- messages ----------

    def _post(self, to: str, kind: str, content: dict, ref: str = "") -> str:
        out = self._call("POST", f"{self._sender}/messages", body={
            "messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": kind, kind: content,
            **({"biz_opaque_callback_data": ref} if ref else {})})  # comes back in every receipt
        try:
            return out["messages"][0]["id"]
        except (KeyError, IndexError, TypeError):
            raise GraphError(None, "no message id in the answer", unclear=True) from None

    def _template(self, to: str, name: str, language: str, values: list[str], ref: str = "") -> str:
        parts = [{"type": "body", "parameters": [{"type": "text", "text": v} for v in values]}] if values else []
        return self._post(to, "template", {"name": name, "language": {"code": language}, **({"components": parts} if parts else {})}, ref)

    def send(self, to: str, from_number: str | None, *, body: str = "", content: tuple[str, dict[str, str]] | None = None,
             ref: str = "") -> str:
        try:
            if content:
                name, language = content[0].rsplit("/", 1)
                return self._template(to, name, language, [content[1][k] for k in sorted(content[1], key=int)], ref)
            return self._post(to, "text", {"preview_url": False, "body": body}, ref)
        except GraphError as exc:
            raise ProviderError(f"Meta {exc.code}" if exc.code is not None else f"Meta could not be reached ({exc})",
                                permanent=not exc.temporary, unconfirmed=exc.unclear) from exc

    def send_test(self, to: str) -> str:
        """One message, to see that the setup works. A test number has Meta's own hello_world; another number uses the first
        wording Meta approved, filled with its samples. Returns the name of what was sent."""
        try:
            rows = [t for t in self._call("GET", f"{self._waba}/message_templates", params={"limit": 100}).get("data", [])
                    if t.get("status") == "APPROVED"]
            test_number = (self._number or "").startswith("+1555")
            rows.sort(key=lambda t: (t.get("name") == "hello_world") != test_number)
            if not rows or (rows[0]["name"] == "hello_world") != test_number:
                raise SetupError("Meta has not approved a message for this account yet, so there is nothing to send")
            part = next((c for c in rows[0].get("components", []) if str(c.get("type")).upper() == "BODY"), {})
            samples = ((part.get("example") or {}).get("body_text") or [[]])[0]
            self._template(to, rows[0]["name"], rows[0]["language"], samples)
            return rows[0]["name"]
        except GraphError as exc:
            raise SetupError(exc.words()) from exc

    # ---------- Meta's approval of a wording ----------

    def create_wording(self, *, name: str, language: str, text: str, samples: list[str], category: str = "marketing") -> str:
        part: dict = {"type": "BODY", "text": text, **({"example": {"body_text": [samples]}} if samples else {})}
        try:
            self._call("POST", f"{self._waba}/message_templates", body={
                "name": name, "language": language, "category": category.upper(), "components": [part]})
        except GraphError as exc:
            if exc.subcode != ALREADY_THERE:  # sent before, for example by a call whose answer got lost
                raise ContentError(exc.words()) from exc
        return f"{name}/{language}"  # Meta sends a wording by its name and language, not by its id

    def ask(self, ref: str, name: str, category: str = "marketing") -> Answer:
        try:
            return self.check(ref)
        except ContentGone:
            return Answer("pending")  # just made: the list can be a moment behind

    def check(self, ref: str) -> Answer:
        name, language = ref.rsplit("/", 1)
        try:
            rows = self._call("GET", f"{self._waba}/message_templates", params={"name": name, "limit": 50}).get("data", [])
            row = next((t for t in rows if t.get("name") == name and t.get("language") == language), None)
            if row is None:
                raise ContentGone("Meta does not have this message any more. Send it again.")
            status = _ANSWER.get(str(row.get("status")).upper(), "pending")
            return Answer(status, self._why(row) if status == "rejected" else None, category_of(row.get("category")))
        except GraphError as exc:
            raise ContentError(exc.words()) from exc

    def _why(self, row: dict) -> str | None:
        reason = row.get("rejected_reason")
        if not reason and row.get("id"):
            try:
                reason = self._call("GET", str(row["id"]), params={"fields": "rejected_reason"}).get("rejected_reason")
            except GraphError:
                pass  # the reason is a help, the answer counts
        return _reason(reason)

    def knows_number(self, number: str) -> bool | None:
        return number == self._number


def _reason(value: str | None) -> str | None:
    """INVALID_FORMAT -> Invalid format"""
    return None if not value or value == "NONE" else value.replace("_", " ").capitalize()[:300]


# ---------- setup ----------

def check_app(app_id: str, app_secret: str) -> str:
    """Do the app id and secret belong together? Returns the app's name in Meta."""
    try:
        return str(call("GET", app_id, f"{app_id}|{app_secret}", params={"fields": "name"}).get("name") or "")
    except GraphError as exc:
        raise SetupError("Meta could not be reached. Try again." if exc.code is None else
                         "Meta does not accept this app ID and app secret. Copy them from the Meta app: App settings > Basic.") from exc


class WebhookError(SetupError):
    """Meta did not confirm that this account's messages come to this site."""


def caller(token: str, app_secret: str) -> routing.Call:
    return lambda method, path, params=None, body=None: call(
        method, path, token, app_secret=app_secret, params=params, body=body)


def check_account(app_id: str, app_secret: str, token: str, waba: str, sender: str, *, url: str, verify_token: str,
                  pin: str = "", keep: bool = False, coexistence: bool = False) -> dict:
    """Try a clinic's keys before they are saved, have Meta send this account's messages here, register the number when
    its PIN is given, and ask Meta whether it may send. A refusal removes our app from the account again, unless `keep`:
    a working connection uses that subscription."""
    try:
        info = call("GET", "debug_token", f"{app_id}|{app_secret}", params={"input_token": token}).get("data") or {}
        if not info.get("is_valid"):
            raise SetupError("Meta says this access token is not valid or has expired")
        if str(info.get("app_id")) != app_id:
            raise SetupError("This access token was made for another Meta app")
        if missing := [s for s in SCOPES if s not in (info.get("scopes") or [])]:
            raise SetupError(f"This access token lacks a permission: {', '.join(missing)}")
        rows = call("GET", f"{waba}/phone_numbers", token, app_secret=app_secret, params={
            "fields": "id,display_phone_number,verified_name,quality_rating", "limit": 100}).get("data") or []
        row = next((n for n in rows if str(n.get("id")) == sender), None)
        if row is None:
            raise SetupError("This phone number ID is not in this WhatsApp Business Account")
        client = caller(token, app_secret)
        # Asked before anything is changed: a number on the WhatsApp Business app is never registered. A site without
        # coexistence asks only when a PIN was given, as nothing else here registers.
        status = client("GET", sender, params={"fields": "is_on_biz_app,platform_type"}) if coexistence or pin else {}
        on_app = status.get("is_on_biz_app") is True
        if on_app:
            if not coexistence:
                raise SetupError("This number is in the WhatsApp Business app, and that is not available on this site yet")
            if status.get("platform_type") != "CLOUD_API":
                raise SetupError("Meta has not finished adding this number to the Cloud API. Try again in a few minutes")
            if pin:
                raise SetupError("This number is in the WhatsApp Business app, so it is not registered. Leave the PIN empty")
        try:
            routing.point_here(client, waba, sender, url, verify_token, app_id)
        except (routing.WebhookNotOurs, GraphError) as exc:
            why = exc.words() if isinstance(exc, GraphError) else str(exc)
            raise WebhookError(f"Not connected. Meta did not confirm that messages come to this site: {why}") from exc
        try:
            if pin:
                call("POST", f"{sender}/register", token, app_secret=app_secret,
                     body={"messaging_product": "whatsapp", "pin": pin})
            health = client("GET", sender, params={"fields": "health_status"}).get("health_status") or {}
            if health.get("can_send_message") not in ("AVAILABLE", "LIMITED"):
                raise SetupError("Meta says this number cannot send messages. Check it in WhatsApp Manager, or enter "
                                 "its two-step verification PIN here to register it")
        except (SetupError, GraphError):
            if not keep:
                routing.withdraw(client, waba, sender, url)
            raise
    except GraphError as exc:
        raise SetupError(exc.words()) from exc
    ends = info.get("expires_at") or 0  # 0: never
    return {"on_app": on_app, "number": plus(row.get("display_phone_number")), "verified_name": row.get("verified_name") or "",
            "quality": row.get("quality_rating") or "",
            "token_expires_at": datetime.fromtimestamp(ends, timezone.utc) if ends else None}


def lost_access(app_id: str, app_secret: str, token: str, waba: str) -> str | None:
    """After an error that could mean many things: does Meta itself say this token no longer reaches this account?
    "invalid_token", "access_removed", or None when Meta does not say so."""
    info = call("GET", "debug_token", f"{app_id}|{app_secret}", params={"input_token": token}).get("data") or {}
    if info.get("is_valid") is False:
        return "invalid_token"
    if info.get("is_valid") is not True:
        return None
    if isinstance(scopes := info.get("scopes"), list) and not set(SCOPES) <= set(scopes):
        return "access_removed"
    for part in info.get("granular_scopes") or []:
        ids = part.get("target_ids")  # left out: the permission counts for every account
        if part.get("scope") in SCOPES and ids is not None and waba not in [str(i) for i in ids]:
            return "access_removed"
    return None


# ---------- webhook ----------

def signed(raw: bytes, header: str | None, app_secret: str) -> bool:
    good = "sha256=" + hmac.new(app_secret.encode(), raw, hashlib.sha256).hexdigest()
    return bool(app_secret) and hmac.compare_digest(good.encode(), (header or "").encode())


def _at(value) -> datetime:
    """When it happened. Meta tries again for days when we do not answer, so "now" could be wrong."""
    now = datetime.now(timezone.utc)
    try:
        return min(datetime.fromtimestamp(int(value), timezone.utc), now)
    except (TypeError, ValueError, OverflowError, OSError):
        return now


def _text(m: dict) -> str | None:
    """The words of a message. None: nothing a person wrote (a reaction, a system note)."""
    kind = str(m.get("type") or "")
    part = m.get(kind) if isinstance(m.get(kind), dict) else {}
    if kind == "text":
        return str(part.get("body") or "")
    if kind == "button":
        return str(part.get("text") or "")
    if kind == "interactive":
        reply = part.get("button_reply") or part.get("list_reply") or {}
        return str(reply.get("title") or "[interactive]")
    if kind in ("image", "video", "document", "audio", "sticker", "location", "contacts"):
        return " ".join(x for x in (f"[{kind}]", str(part.get("caption") or "")) if x)  # we do not fetch the file
    return None


def events(payload: dict) -> list[Event]:
    """Meta's webhook call in our own words. What we do not use is left out: old chats and the phone's contacts are never read.
    account_update is read by whatsapp_connect."""
    out: list[Event] = []
    for entry in payload.get("entry") or []:
        waba = str(entry.get("id") or "")
        for change in entry.get("changes") or []:
            if change.get("field") in DISCARDED_FIELDS:
                continue  # dropped unread, whether or not the Meta app is subscribed to them
            field, v = change.get("field"), change.get("value") or {}
            sender = str((v.get("metadata") or {}).get("phone_number_id") or "")
            if field == "messages":
                for m in v.get("messages") or []:
                    text = _text(m)
                    if text is None:
                        continue
                    if not m.get("from"):
                        log.warning("a WhatsApp message came without a phone number (the person hides it): not matched")
                        continue
                    out.append(Event("message", sender, waba, plus(m["from"]), str(m.get("id") or ""), text, _at(m.get("timestamp"))))
                for s in v.get("statuses") or []:
                    status = {"sent": "sent", "delivered": "delivered", "read": "delivered", "played": "delivered", "failed": "failed"}.get(s.get("status"))
                    code = next((e.get("code") for e in s.get("errors") or []), None)
                    if status:
                        out.append(Event("status", sender, waba, message_id=str(s.get("id") or ""), status=status,
                                         detail=f"Meta {code}" if code else None, ref=str(s.get("biz_opaque_callback_data") or "")))
            elif field == "smb_message_echoes":  # typed on the clinic's own phone
                for m in v.get("message_echoes") or []:
                    if m.get("type") == "revoke":  # the clinic deleted a message on its phone
                        original = str((m.get("revoke") or {}).get("original_message_id") or "")
                        if original:
                            out.append(Event("phone_revoke", sender, waba, message_id=original))
                        continue
                    text = _text(m)
                    if text is not None and m.get("to"):
                        out.append(Event("phone_message", sender, waba, plus(m["to"]), str(m.get("id") or ""), text, _at(m.get("timestamp"))))
            elif field == "message_template_status_update":
                status = _ANSWER.get(str(v.get("event")).upper())
                if status in STATUSES:
                    out.append(Event("wording", account_ref=waba, status=status, detail=_reason(v.get("reason")) if status != "approved" else None,
                                     ref=f"{v.get('message_template_name')}/{v.get('message_template_language')}"))
    return out


def expired(token_expires_at: datetime | None, within: timedelta = timedelta(0)) -> bool:
    return token_expires_at is not None and token_expires_at <= datetime.now(timezone.utc) + within
