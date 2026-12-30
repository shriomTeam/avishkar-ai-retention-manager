"""WhatsApp module: message rates and what each delivered message cost. There is no WhatsApp integration yet:
when one exists, it records messages with channel "whatsapp" and their category, and this prices them."""

from app.modules.whatsapp.models import WhatsAppRate
from app.modules.whatsapp.service import CATEGORIES, price_delivered, set_rate

__all__ = ["CATEGORIES", "WhatsAppRate", "price_delivered", "set_rate"]
