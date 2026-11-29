"""One line of status for each channel, for the Connections page."""

from app.modules.outreach import email_config, numbers
from app.modules.tenancy import Tenant


def sms_summary(tenant: Tenant) -> tuple[bool, str]:
    if not numbers.enabled():
        return False, "Test mode · messages are not delivered"
    if not tenant.sms_from_number:
        return False, "Needs a sending number"
    return True, f"Connected · sends from {tenant.sms_from_number}"


def email_summary(tenant: Tenant) -> tuple[bool, str]:
    if not email_config.live():
        return False, "Test mode · messages are not delivered"
    es = email_config.email_settings(tenant)
    if not es["postal_address"]:
        return False, "Needs sender details"
    return True, f"Connected · sends from {es['from_email']}"

