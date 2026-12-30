"""Operational events for the monitor service (apps/monitor).

An event is one JSON line on stdout. In the cloud, Cloud Logging picks it up and a log sink forwards it, so the app
makes no network call. On a laptop there is no Cloud Logging, so the line is also posted to the monitor in the
background. Events carry codes and internal ids only: never a name, a number, an address or message text.
"""

import base64
import json
import logging
import os
import re
import sys
import threading
import uuid
from datetime import datetime, timezone

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)
PROVIDER_CODE = re.compile(r"^(Twilio|SendGrid|Meta) (\d+)$")  # the only error messages known to hold no personal data


def error_code(error: BaseException | str | int | None) -> str | None:
    if error is None or error == "":
        return None
    match = PROVIDER_CODE.match(str(error))
    if match:
        return f"{match[1]}:{match[2]}"
    if isinstance(error, BaseException):
        return type(error).__name__
    return str(error) if str(error).isdigit() else None


def build(event: str, *, severity: str = "ERROR", tenant_id=None, ref=None, error=None, channel: str | None = None,
          job: str | None = None, ok: bool | None = None) -> dict:
    line = {"severity": severity, "app": "retention", "event": event,
            "service": os.environ.get("K_SERVICE") or os.environ.get("CLOUD_RUN_JOB") or get_settings().app_mode,
            "tenant_id": str(tenant_id) if tenant_id else None, "ref": str(ref) if ref else None,
            "error_code": error_code(error), "channel": channel, "job": job, "ok": ok}
    return {k: v for k, v in line.items() if v is not None}


def _post(url: str, token: str, line: dict) -> None:
    """Local only: the same envelope Pub/Sub sends in the cloud."""
    entry = {"jsonPayload": line, "severity": line["severity"], "insertId": uuid.uuid4().hex,
             "timestamp": datetime.now(timezone.utc).isoformat()}
    body = {"message": {"data": base64.b64encode(json.dumps(entry).encode()).decode(), "messageId": entry["insertId"]}}
    try:
        httpx.post(url, json=body, headers={"x-monitor-token": token}, timeout=10)
    except httpx.HTTPError as exc:
        log.debug("monitor not reachable: %s", type(exc).__name__)


def emit(event: str, **fields) -> None:
    """Report something to the monitor. It must never break or slow the work that reports it."""
    try:
        line = build(event, **fields)
        sys.stdout.write(json.dumps(line) + "\n")
        sys.stdout.flush()
        s = get_settings()
        if s.env == "local" and s.events_url:
            # Not a daemon thread: a short job must not exit before its "finished" event is sent.
            threading.Thread(target=_post, args=(s.events_url, s.events_token, line)).start()
    except Exception:  # noqa: BLE001
        log.exception("could not report event %s", event)


def reported(exc: BaseException) -> BaseException:
    """Mark an exception that already has its own event, so it is not counted again as an unhandled error."""
    exc._reported = True  # type: ignore[attr-defined]
    return exc
