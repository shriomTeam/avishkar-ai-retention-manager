"""Outreach module: consent checks, SMS and email sending, channel setup. Replies and webhooks come later."""

from app.modules.outreach.models import Message
from app.modules.outreach.service import (
    check_eligibility,
    record_email_unsubscribe,
    record_inbound_sms,
    send_action,
    send_test_email,
    update_delivery,
)
from app.modules.outreach.status import email_setup_problem, email_summary, sms_summary

__all__ = [
    "Message", "check_eligibility", "email_setup_problem", "email_summary", "record_email_unsubscribe", "record_inbound_sms",
    "send_action", "send_test_email", "sms_summary", "update_delivery",
]
