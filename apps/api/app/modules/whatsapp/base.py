"""What every WhatsApp provider offers. The rest of the app only knows this file, so a provider can be swapped per clinic.

To add a provider: write one class with these methods, add it to PROVIDERS in service.py, and turn its webhook calls into
`Event`s (see webhooks/router.py). Nothing else changes: cards, consent, STOP, limits and approvals stay as they are.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

STATUSES = ("approved", "rejected", "paused", "disabled")  # Meta's answers about a wording. Anything else means: wait
_SLOT = re.compile(r"\{([a-z_]+)\}")


class ContentError(Exception):
    """The provider did not take a request about a wording. The text is short and safe to show to an admin."""


class ContentGone(ContentError):
    """The provider does not know this wording any more. It has to be sent again."""


class SetupError(Exception):
    """The WhatsApp setup is not right. The text is safe to show to an admin."""


class Gateway(Protocol):
    name: str  # stored on every message
    account: str  # whose approvals these are. A wording approved for one account means nothing to another one
    live: bool  # False: nothing is delivered

    def send(self, to: str, from_number: str | None, *, body: str = "", content: tuple[str, dict[str, str]] | None = None) -> str: ...
    # content: the wording Meta approved (its id) and the details for its places. Without it, `body` goes out as typed,
    # which WhatsApp allows only within 24 hours after the patient wrote. Raises ProviderError.

    def create_wording(self, *, name: str, language: str, text: str, samples: list[str]) -> str: ...
    # Saves a wording with numbered places and returns its id (at most 120 characters). Raises ContentError.

    def ask(self, ref: str, name: str) -> tuple[str, str | None]: ...
    # Asks Meta to approve it, or reads the answer when it was asked before. Returns (one of STATUSES or "pending", reason).

    def check(self, ref: str) -> tuple[str, str | None]: ...

    def knows_number(self, number: str) -> bool | None: ...
    # Can this account send from the number? None when we cannot tell.


@dataclass(frozen=True)
class Event:
    """Something a provider told us through its webhook, in our own words."""

    kind: Literal["message", "status", "phone_message", "choice", "wording", "account"]
    sender_ref: str = ""  # the provider's id of the clinic's number
    account_ref: str = ""  # the provider's id of the clinic's WhatsApp account
    phone: str = ""  # the patient's number, +33612345678
    message_id: str = ""
    text: str = ""
    at: datetime | None = None
    status: str = ""  # status: sent | delivered | failed. choice: stop | start. wording: see STATUSES. account: lost | back
    detail: str | None = None  # an error code or a reason
    ref: str = ""  # the wording


def slots_in_order(text: str) -> list[str]:
    """Every place in the text, one by one. A detail used twice is two places: Meta wants 1, 2, 3 without gaps."""
    return _SLOT.findall(text)


def numbered(text: str) -> str:
    """{first_name} ... {clinic_name} -> {{1}} ... {{2}}"""
    n = iter(range(1, 100))
    return _SLOT.sub(lambda m: f"{{{{{next(n)}}}}}", text)


def variables(values: list[str]) -> dict[str, str]:
    return {str(i): v for i, v in enumerate(values, 1)}
