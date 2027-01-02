"""WhatsApp connect module: each clinic links its own WhatsApp number through Meta's Embedded Signup.

Only the connection lives here (account, token, status, account webhooks, and the syncs of a number that stays in
the WhatsApp Business app). whatsapp_send sends through it.
Public interface: the account model, the connect/disconnect functions and the two routers.
"""

from app.modules.whatsapp_connect import coexistence, routing
from app.modules.whatsapp_connect.coexistence import run_syncs
from app.modules.whatsapp_connect.meta import check_config, mode, server_keys
from app.modules.whatsapp_connect.models import WhatsAppAccount, WhatsAppWebhookSeen
from app.modules.whatsapp_connect.service import (
    ConnectError,
    available,
    card,
    config,
    connect,
    disconnect,
    hold_message_id,
    live,
    remember_revoked,
    retry,
    state,
    token_refused,
    view,
    was_revoked,
)

__all__ = [
    "ConnectError",
    "WhatsAppAccount",
    "WhatsAppWebhookSeen",
    "available",
    "card",
    "coexistence",
    "check_config",
    "config",
    "connect",
    "disconnect",
    "hold_message_id",
    "live",
    "remember_revoked",
    "mode",
    "retry",
    "routing",
    "run_syncs",
    "server_keys",
    "state",
    "token_refused",
    "view",
    "was_revoked",
]
