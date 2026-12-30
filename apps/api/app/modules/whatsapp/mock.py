"""Test mode: nothing is delivered, and every wording counts as approved."""

import logging
import uuid

log = logging.getLogger(__name__)


class MockGateway:
    name = account = "mock"
    live = False

    def __init__(self, *_):
        pass

    def send(self, to: str, from_number: str | None, *, body: str = "", content: tuple[str, dict[str, str]] | None = None) -> str:
        log.info("MOCK WHATSAPP to ***%s (%s)", to[-4:], "approved message" if content else f"{len(body)} chars")
        return f"mock-{uuid.uuid4()}"

    def create_wording(self, **_) -> str:
        return f"mock-{uuid.uuid4().hex}"

    def ask(self, ref: str, name: str) -> tuple[str, str | None]:
        return "approved", None

    def check(self, ref: str) -> tuple[str, str | None]:
        return "approved", None

    def knows_number(self, number: str) -> bool | None:
        return None
