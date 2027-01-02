"""Which of our sites Meta sends a clinic's messages to.

One Meta app has one callback URL, but each region has its own site and database. So every site points each WhatsApp
Business Account it connects at itself (a "webhook override"). Without one, Meta uses the app's callback URL, which is
the other region's site for some of our clinics. So a connection only counts once Meta confirms the override, and when
it cannot, our subscription is removed: no webhooks at all is better than patient messages in the wrong region.

Only some webhook fields follow an override (messages, smb_message_echoes, history and
smb_app_state_sync do; template and account events do not):
https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/override/

`call(method, path, params=None, body=None)` makes one Graph API call with the clinic's token.
"""

from collections.abc import Callable

Call = Callable[..., dict]
# Meta's codes that are worth another try: too many calls, or Meta is down
TEMPORARY = {1, 2, 4, 80007, 130429, 131000, 131016, 131056, 131057, 131064, 133004, 133015, 2494100}


class WebhookNotOurs(Exception):
    """Meta did not confirm that this number's messages come to this site."""


def callback_url(public_base_url: str) -> str:
    return f"{public_base_url.rstrip('/')}/webhooks/whatsapp/meta"


def read(call: Call, phone_number_id: str) -> tuple[str | None, str | None]:
    """(the override that counts for this number, the app's own callback URL). The number's override wins over the
    account's."""
    found = call("GET", phone_number_id, params={"fields": "webhook_configuration"}).get("webhook_configuration")
    found = found if isinstance(found, dict) else {}
    return found.get("phone_number") or found.get("whatsapp_business_account"), found.get("application")


def subscribed(call: Call, waba_id: str, app_id: str) -> bool:
    """Is our app on the list of apps that get this account's webhooks? An override alone does not say so."""
    rows = call("GET", f"{waba_id}/subscribed_apps").get("data") or []
    return any(
        str((row.get("whatsapp_business_api_data") or {}).get("id")) == app_id for row in rows if isinstance(row, dict)
    )


def point_here(call: Call, waba_id: str, phone_number_id: str, url: str, verify_token: str, app_id: str) -> None:
    """Have our app subscribed to this account and its messages sent to `url`. Raises when Meta does not confirm both:
    WebhookNotOurs, or the client's own error. After a failure our app stays only where messages already come to `url`, and
    the error's `arrives` says whether they still do."""
    if not url.startswith("https://"):
        raise WebhookNotOurs("the public address of this site is not https")
    override, app_url = read(call, phone_number_id)
    on = None  # not known
    try:
        on = subscribed(call, waba_id, app_id)
        if on and override == url:
            return  # already so: nothing is written, so nothing can break
        account = f"{waba_id}/subscribed_apps"
        if not on:  # Meta wants the app subscribed before it takes an override. Never repeated: it clears the override
            call("POST", account)
            on = True
        call("POST", account, body={"override_callback_uri": url, "verify_token": verify_token})
        override, app_url = read(call, phone_number_id)
        if (override or app_url) != url:
            raise WebhookNotOurs("Meta sends this number's messages somewhere else")
        on = subscribed(call, waba_id, app_id)
        if not on:
            raise WebhookNotOurs("our app is not subscribed to this account")
    except Exception as exc:
        here = (override or app_url) == url  # the address in use
        exc.arrives = here and on is not False
        if not here:
            withdraw(call, waba_id, phone_number_id, url)
        raise


def withdraw(call: Call, waba_id: str, phone_number_id: str, url: str) -> None:
    """Remove our app from the account, unless the account points at another of our sites on purpose. Best effort."""
    try:
        override = read(call, phone_number_id)[0]
    except Exception:
        override = None  # unknown: assume the app's own URL, which may be the other region
    if override and override != url:
        return
    try:
        call("DELETE", f"{waba_id}/subscribed_apps")
    except Exception:
        pass  # the caller reports the failure, and the regular check tries again
