"""Templates module: the pool of approved message templates, and filling one for a patient without the AI."""

from app.modules.templates.local_text import preview_voice
from app.modules.templates.models import MessageTemplate, TemplateJob
from app.modules.templates.service import (
    TemplateError,
    add_starters,
    add_whatsapp,
    another_version,
    approve,
    campaign_choices,
    campaign_fit,
    fill_missing,
    refresh_whatsapp,
    register_whatsapp,
    reopen_waiting,
    send_problem,
    totals,
    whatsapp_counts,
    whatsapp_event,
    whatsapp_message,
    write_action,
)

__all__ = ["MessageTemplate", "TemplateError", "TemplateJob", "add_starters", "another_version", "approve", "campaign_choices", "campaign_fit", "fill_missing", "preview_voice",
           "reopen_waiting", "send_problem", "totals", "write_action",
           "add_whatsapp", "refresh_whatsapp", "register_whatsapp", "whatsapp_counts", "whatsapp_event", "whatsapp_message"]
