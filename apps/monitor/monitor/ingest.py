"""Turns one log entry, as Pub/Sub pushes it, into an Event. Only known, code-like values are kept."""

import base64
import json
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from monitor.db import Event

CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")  # no spaces, no "@", no "+": not a name, number or address
SEVERITIES = ("INFO", "WARNING", "ERROR", "CRITICAL")


def _code(value, limit: int = 64) -> str | None:
    s = str(value) if value is not None else ""
    return s if CODE.match(s) and len(s) <= limit else None


def _uuid(value) -> str | None:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def _time(value) -> datetime:
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def decode_push(body: dict) -> tuple[dict, str]:
    """The log entry inside a Pub/Sub push, and the message id. Raises ValueError for anything else."""
    try:
        message = body["message"]
        entry = json.loads(base64.b64decode(message["data"], validate=True))
        if not isinstance(entry, dict):
            raise ValueError("not an object")
        return entry, str(message.get("messageId") or message.get("message_id") or "")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("not a Pub/Sub message") from exc


def to_event(entry: dict, message_id: str) -> dict | None:
    """Three kinds of entry count: our own event line, a 5xx request, and a Cloud Run crash line."""
    payload = entry.get("jsonPayload") if isinstance(entry.get("jsonPayload"), dict) else {}
    labels = ((entry.get("resource") or {}).get("labels") or {})
    service = _code(labels.get("service_name") or labels.get("job_name") or payload.get("service")) or "unknown"
    event_id = str(entry.get("insertId") or message_id)[:128]
    base = {"id": event_id, "ts": _time(entry.get("timestamp")), "service": service, "tenant_id": None, "ref": None,
            "error_code": None, "channel": None, "job": None, "ok": None}
    if not event_id:
        return None

    if payload.get("app") == "retention":
        name = _code(payload.get("event"), 48)
        if not name:
            return None
        severity = str(entry.get("severity") or payload.get("severity") or "ERROR").upper()
        ok = payload.get("ok")
        return {**base, "name": name, "severity": severity if severity in SEVERITIES else "ERROR",
                "tenant_id": _uuid(payload.get("tenant_id")), "ref": _code(payload.get("ref")),
                "error_code": _code(payload.get("error_code")), "channel": _code(payload.get("channel"), 16),
                "job": _code(payload.get("job"), 32), "ok": ok if isinstance(ok, bool) else None}

    # The two kinds below carry URLs or stack traces. Keep only the service and the status.
    status = (entry.get("httpRequest") or {}).get("status")
    if isinstance(status, int) and status >= 500:
        return {**base, "name": "http_5xx", "severity": "ERROR", "error_code": str(status)}
    if str(entry.get("logName", "")).endswith("varlog%2Fsystem"):
        return {**base, "name": "container_error", "severity": "ERROR"}
    return None


def save(db: Session, event: dict) -> bool:
    """False when this entry was saved before (Pub/Sub may deliver twice)."""
    statement = insert(Event).values(**event).on_conflict_do_nothing(index_elements=["id"]).returning(Event.id)
    return db.scalar(statement) is not None
