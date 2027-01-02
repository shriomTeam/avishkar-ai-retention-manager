"""WhatsApp connect module: each clinic links its own WhatsApp number through Meta's Embedded Signup.

Only the connection lives here (account, token, status, account webhooks). whatsapp_send sends through it.
Public interface: the account model, the connect/disconnect functions and the two routers.
"""

from app.modules.whatsapp_connect import routing
from app.modules.whatsapp_connect.meta import check_config, mode, server_keys
from app.modules.whatsapp_connect.models import WhatsAppAccount, WhatsAppWebhookSeen
from app.modules.whatsapp_connect.service import (
    ConnectError,
    available,
    card,
    config,
    connect,
    disconnect,
    live,
    retry,
    state,
    token_refused,
    view,
)

__all__ = [
    "ConnectError",
    "WhatsAppAccount",
    "WhatsAppWebhookSeen",
    "available",
    "card",
    "check_config",
    "config",
    "connect",
    "disconnect",
    "live",
    "mode",
    "retry",
    "routing",
    "server_keys",
    "state",
    "token_refused",
    "view",
]
