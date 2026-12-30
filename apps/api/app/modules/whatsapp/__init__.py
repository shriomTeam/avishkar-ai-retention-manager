"""WhatsApp module: message rates and what each delivered message cost. outreach records messages with channel "whatsapp"
and their category, and this prices them. Sending is in whatsapp_send, a clinic's own number in whatsapp_connect."""

from app.modules.whatsapp.models import WhatsAppRate
from app.modules.whatsapp.service import CATEGORIES, price_delivered, set_rate

__all__ = ["CATEGORIES", "WhatsAppRate", "price_delivered", "set_rate"]
