"""The one-minute check: what did not happen cannot send an event, so the monitor goes and looks."""

import logging
import time
from datetime import datetime, timedelta, timezone

import google.auth
import google.oauth2.id_token
import httpx
from google.auth.transport.requests import AuthorizedSession
from google.auth.transport.requests import Request as GoogleRequest
from sqlalchemy import delete, text
from sqlalchemy.orm import Session

from monitor import appdata, notify, rules
from monitor.config import get_settings
from monitor.db import Event, Sample, SessionLocal

log = logging.getLogger(__name__)

# /healthz is reserved by Cloud Run on run.app addresses (it answers 404), so real routes are used.
HEALTH_PATHS = {"api": "/api/auth/config", "web": "/login", "worker": "/health"}

# While the database is down nothing can be saved, so this one alert lives in memory.
_db_failures = 0
_db_alerted = False


def ping(name: str, base: str) -> tuple[bool, float]:
    headers = {}
    url = base.rstrip("/")
    started = time.monotonic()
    try:
        if name == "worker" and not get_settings().is_local:  # private service: call it with an identity token
            headers["Authorization"] = f"Bearer {google.oauth2.id_token.fetch_id_token(GoogleRequest(), url)}"
        r = httpx.get(url + HEALTH_PATHS[name], headers=headers, timeout=10)
        ok = r.status_code < 400
    except Exception as exc:  # noqa: BLE001 - any failure means "not healthy"
        log.warning("%s health check failed: %s", name, type(exc).__name__)
        ok = False
    return ok, (time.monotonic() - started) * 1000


def queue_depth(queue: str, now: datetime) -> float | None:
    """From Cloud Monitoring. None when it cannot be read (always on a laptop)."""
    s = get_settings()
    if s.is_local or not s.gcp_project:
        return None
    try:
        creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/monitoring.read"])
        r = AuthorizedSession(creds).get(
            f"https://monitoring.googleapis.com/v3/projects/{s.gcp_project}/timeSeries", timeout=10,
            params={"filter": 'metric.type="cloudtasks.googleapis.com/queue/depth" AND '
                              f'resource.labels.queue_id="{queue}"',
                    "interval.startTime": (now - timedelta(minutes=10)).isoformat(),
                    "interval.endTime": now.isoformat()})
        r.raise_for_status()
        series = r.json().get("timeSeries", [])
        # No series means Google recorded nothing for the queue: it is empty.
        return float(series[0]["points"][0]["value"]["int64Value"]) if series else 0.0
    except Exception as exc:  # noqa: BLE001
        log.warning("queue depth for %s not read: %s", queue, type(exc).__name__)
        return None


def _database_ok() -> bool:
    try:
        with SessionLocal() as db:
            db.execute(text("select 1 from retention.tenants limit 1"))
        return True
    except Exception as exc:  # noqa: BLE001
        log.error("database check failed: %s", type(exc).__name__)
        return False


def database_failed() -> None:
    global _db_failures, _db_alerted
    _db_failures += 1
    if _db_failures >= 3 and not _db_alerted:
        head = notify.tagged("CRITICAL: Database is down")
        message = f"{head}\nThe monitor could not reach it {_db_failures} times in a row.\n{get_settings().public_url}"
        results = [notify.deliver(c, head, message) for c in notify.channels_ready()]
        _db_alerted = None in results


def database_recovered() -> None:
    global _db_failures, _db_alerted
    if _db_alerted:
        head = notify.tagged("RESOLVED: Database is down")
        for c in notify.channels_ready():
            notify.deliver(c, head, f"{head}\n{get_settings().public_url}")
    _db_failures, _db_alerted = 0, False


def clean_up(db: Session, now: datetime) -> None:
    before = now - timedelta(days=get_settings().retention_days)
    db.execute(delete(Event).where(Event.ts < before))
    db.execute(delete(Sample).where(Sample.ts < before))


def run_check(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    if not _database_ok():
        database_failed()
        return {"ok": False, "database": False}
    database_recovered()
    s = get_settings()
    samples: dict[str, float] = {"health:database": 1.0}
    for name, base in (("api", s.api_url), ("web", s.web_url), ("worker", s.worker_url)):
        if base:
            ok, ms = ping(name, base)
            samples[f"health:{name}"] = float(ok)
            samples[f"latency:{name}"] = round(ms, 1)
    for queue in s.queues:
        depth = queue_depth(queue, now)
        if depth is not None:
            samples[f"queue:{queue}"] = depth

    with SessionLocal() as db:
        cfg = rules.settings_for(db)
        for kind in appdata.STUCK:
            samples[f"stuck:{kind}"] = float(sum(appdata.stuck(db, kind, now, cfg[kind].threshold).values()))
        db.add_all(Sample(ts=now, name=name, value=value) for name, value in samples.items())
        db.flush()
        rules.evaluate(db, now)
        if now.minute == 0:
            clean_up(db, now)
        db.commit()
    with SessionLocal() as db:
        sent = notify.send_pending(db, now)
        db.commit()
    return {"ok": True, "database": True, "samples": len(samples), "notified": sent}
