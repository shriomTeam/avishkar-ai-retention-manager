"""Email sender settings for a clinic, and checks against SendGrid.

To send, a clinic needs: a from name, a from address on a domain that SendGrid has verified, and a postal address
(US CAN-SPAM law requires one in every marketing email). A reply-to inbox comes later with replies.
"""

import logging

import httpx

from app.core.config import get_settings
from app.modules.tenancy import Tenant, tenant_setting

log = logging.getLogger(__name__)
SENDGRID = "https://api.sendgrid.com/v3"


def email_settings(tenant: Tenant) -> dict:
    s = get_settings()
    return {
        "from_name": tenant_setting(tenant, "email_from_name") or tenant.name,
        "from_email": tenant_setting(tenant, "email_from_address") or s.sendgrid_from_email,
        "postal_address": tenant_setting(tenant, "email_postal_address") or "",
    }


def live() -> bool:
    s = get_settings()
    return s.email_provider == "sendgrid" and bool(s.sendgrid_api_key)


def _get(path: str):
    r = httpx.get(f"{SENDGRID}{path}", headers={"Authorization": f"Bearer {get_settings().sendgrid_api_key}"}, timeout=15)
    r.raise_for_status()
    return r.json()


def verified_domains() -> list[dict] | None:
    """Domains authenticated in SendGrid. None when the API key may not read them."""
    try:
        return [{"domain": d["domain"], "valid": bool(d.get("valid"))} for d in _get("/whitelabel/domains")]
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        log.warning("could not read SendGrid domains: %s", type(exc).__name__)
        return None


def verified_senders() -> list[str] | None:
    try:
        return [r["from_email"].lower() for r in _get("/verified_senders").get("results", []) if r.get("verified")]
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None


def check_from_address(address: str) -> dict:
    """Is this address allowed to send? ok is True, False, or None when we cannot tell."""
    if not live():
        return {"ok": None, "reason": "Test mode: SendGrid is not turned on, so nothing is checked."}
    domain = address.split("@")[-1].lower()
    domains = verified_domains()
    if domains is not None and any(d["valid"] and (domain == d["domain"] or domain.endswith("." + d["domain"])) for d in domains):
        return {"ok": True, "reason": f"{domain} is verified in SendGrid."}
    senders = verified_senders()
    if senders is not None and address.lower() in senders:
        return {"ok": True, "reason": "This address is a verified single sender."}
    if domains is None and senders is None:
        return {"ok": None, "reason": "SendGrid did not let us check. The API key may not have the Sender Authentication permission."}
    return {"ok": False, "reason": f"{domain} is not verified in SendGrid. Verify the domain or the address there first."}
