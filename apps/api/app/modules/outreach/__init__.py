"""Outreach module: consent checks, SMS, WhatsApp and email sending, channel setup. Replies and webhooks come later."""

from app.modules.outreach import unsubscribe
from app.modules.outreach.models import Message
from app.modules.outreach.providers import get_email_provider
from app.modules.outreach.service import (
    StaffTextError,
    auto_reply_enabled,
    check_eligibility,
    is_valid_email,
    messaged_recently,
    process_inbound,
    quiet_hours_delay,
    record_email_unsubscribe,
    record_inbound_sms,
    record_inbound_whatsapp,
    record_whatsapp_event,
    resolve_conversation,
    send_action,
    send_staff_text,
    send_test_email,
    send_test_sms,
    set_sentiment,
    sms_footer,
    update_delivery,
)
from app.modules.outreach.status import email_setup_problem, email_summary, sms_summary, whatsapp_summary

__all__ = [
    "Message", "auto_reply_enabled", "check_eligibility", "get_email_provider", "is_valid_email", "messaged_recently",
    "quiet_hours_delay", "sms_footer", "unsubscribe", "email_setup_problem", "email_summary", "process_inbound",
    "record_email_unsubscribe", "record_inbound_sms", "resolve_conversation", "send_action", "send_staff_text", "StaffTextError", "send_test_email", "send_test_sms", "sms_summary",
    "update_delivery", "record_inbound_whatsapp", "record_whatsapp_event", "whatsapp_summary", "set_sentiment",
]
