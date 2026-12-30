"""WhatsApp connect module: each clinic links its own WhatsApp number through Meta's Embedded Signup.

Only the connection lives here (account, token, status, account webhooks). Sending, templates and consent come later.
Public interface: the account model, the connect/disconnect functions and the two routers.
"""

from app.modules.whatsapp_connect.meta import check_config, mode
from app.modules.whatsapp_connect.models import WhatsAppAccount, WhatsAppWebhookSeen
from app.modules.whatsapp_connect.service import ConnectError, card, config, connect, disconnect, retry, view

__all__ = [
    "ConnectError",
    "WhatsAppAccount",
    "WhatsAppWebhookSeen",
    "card",
    "check_config",
    "config",
    "connect",
    "disconnect",
    "mode",
    "retry",
    "view",
]
