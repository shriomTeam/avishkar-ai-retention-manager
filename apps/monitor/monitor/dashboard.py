"""What the dashboard pages read. Everything comes from the database, so a page load never calls Google."""

from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from monitor import appdata, notify
from monitor.config import get_settings
from monitor.db import Alert, Event, Recipient, Sample
from monitor.rules import JOBS, RULES, settings_for

RANGES = {"24h": (timedelta(hours=24), "hour"), "7d": (timedelta(days=7), "day"), "30d": (timedelta(days=30), "day")}
SERVICES = ("api", "web", "worker", "database")
STALE = timedelta(minutes=3)  # no check for this long: the state is unknown, not healthy


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _latest(db: Session, name: str) -> Sample | None:
    return db.scalar(select(Sample).where(Sample.name == name).order_by(Sample.ts.desc()).limit(1))


def health(db: Session, since: datetime, now: datetime) -> list[dict]:
    out = []
    for name in SERVICES:
        last = _latest(db, f"health:{name}")
        latency = _latest(db, f"latency:{name}")
        total, good = db.execute(select(func.count(), func.coalesce(func.sum(Sample.value), 0))
                                 .where(Sample.name == f"health:{name}", Sample.ts >= since)).one()
        state = "unknown" if last is None or now - last.ts > STALE else "up" if last.value else "down"
        out.append({"name": name, "state": state, "ms": round(latency.value) if latency and name != "database" else None,
                    "uptime": round(100 * good / total, 2) if total else None, "checked_at": _iso(last.ts) if last else None})
    return out


def queues(db: Session, since: datetime, bucket: str) -> list[dict]:
    out = []
    for queue in get_settings().queues:
        last = _latest(db, f"queue:{queue}")
        t = func.date_trunc(bucket, Sample.ts, "UTC").label("t")
        rows = db.execute(select(t, func.max(Sample.value)).where(Sample.name == f"queue:{queue}", Sample.ts >= since)
                          .group_by(t).order_by(t)).all()
        out.append({"name": queue, "depth": int(last.value) if last else None,
                    "series": [{"t": r[0].isoformat(), "depth": int(r[1])} for r in rows]})
    return out


def jobs(db: Session) -> list[dict]:
    out = []
    for job in JOBS:
        last = db.scalar(select(Event).where(Event.name == "job_finished", Event.job == job).order_by(Event.ts.desc()).limit(1))
        out.append({"name": job, "last_run": _iso(last.ts) if last else None, "ok": last.ok if last else None})
    return out


def alert_dict(a: Alert) -> dict:
    return {"id": a.id, "rule": a.rule_key, "title": a.title, "severity": a.severity, "where": a.scope_label, "detail": a.detail,
            "opened_at": _iso(a.opened_at), "resolved_at": _iso(a.resolved_at), "sent": a.open_sent, "notify_error": a.notify_error}


def overview(db: Session, range_key: str, tenant_id: str | None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    span, bucket = RANGES[range_key]
    since = now - span
    names = appdata.clinics(db)
    open_alerts = db.scalars(select(Alert).where(Alert.resolved_at.is_(None)).order_by(Alert.severity, Alert.opened_at.desc())).all()
    if tenant_id:  # a clinic's view still shows problems that hit everyone
        open_alerts = [a for a in open_alerts if a.scope == tenant_id or a.scope not in names]
    clinic_rows = appdata.clinic_rows(db, since)
    for row in clinic_rows:
        row["alerts"] = sum(1 for a in open_alerts if a.scope == row["id"])
    clinic_rows.sort(key=lambda r: (-r["alerts"], -r["failed"], r["name"].lower()))
    stuck = {}
    for kind in appdata.STUCK:
        cfg = settings_for(db)[kind]
        counts = appdata.stuck(db, kind, now, cfg.threshold)
        stuck[kind] = counts.get(tenant_id, 0) if tenant_id else sum(counts.values())
    return {
        "generated_at": now.isoformat(), "range": range_key, "bucket": bucket,
        "clinics": [{"id": k, "name": v} for k, v in names.items()],
        "health": health(db, since, now),
        "alerts": [alert_dict(a) for a in open_alerts],
        "messages": appdata.message_totals(db, since, tenant_id),
        "series": appdata.message_series(db, since, now, bucket, tenant_id),
        "work": {**appdata.ai_and_replies(db, since, tenant_id), **stuck},
        "queues": queues(db, since, bucket),
        "jobs": jobs(db),
        "connections": appdata.connections(db, tenant_id),
        "clinic_rows": clinic_rows,
    }


def alerts_page(db: Session) -> dict:
    cfg = settings_for(db)
    history = db.scalars(select(Alert).order_by(Alert.resolved_at.is_(None).desc(), Alert.opened_at.desc()).limit(200)).all()
    return {
        "channels": {"slack": bool(get_settings().slack_url), "email": "email" in notify.channels_ready(db),
                     "sendgrid": get_settings().email_ready},
        "recipients": recipient_list(db),
        "rules": [{"key": r.key, "title": r.title, "group": r.group, "severity": r.severity, "unit": r.unit, "prefix": r.prefix,
                   "threshold": cfg[r.key].threshold, "window_minutes": cfg[r.key].window_minutes,
                   "has_window": r.window is not None, "enabled": cfg[r.key].enabled, "slack": cfg[r.key].slack,
                   "email": cfg[r.key].email, "updated_by": cfg[r.key].updated_by,
                   "updated_at": _iso(cfg[r.key].updated_at)} for r in RULES.values()],
        "history": [alert_dict(a) for a in history],
    }


def recipient_list(db: Session) -> list[dict]:
    fixed = get_settings().fixed_recipients
    saved = db.scalars(select(Recipient).order_by(Recipient.added_at))
    return [{"email": e, "added_by": None, "fixed": True} for e in fixed] + [
        {"email": r.email, "added_by": r.added_by, "fixed": False} for r in saved if r.email not in fixed]


def send_test_alert(db: Session) -> dict:
    ready = notify.channels_ready(db)
    head = notify.tagged("TEST: the Retention monitor can reach this channel.")
    message = f"{head}\n{get_settings().public_url}"
    errors = {c: notify.deliver(c, notify.tagged("Test alert from the Retention monitor"), message) for c in ready}
    return {"sent": [c for c, e in errors.items() if e is None], "errors": [e for e in errors.values() if e]}


def log_link(event_id: str) -> str | None:
    s = get_settings()
    if s.is_local or not s.gcp_project:
        return None
    return f"https://console.cloud.google.com/logs/query;query={quote(f'insertId=\"{event_id}\"')}?project={s.gcp_project}"


def logs(db: Session, range_key: str, tenant_id: str | None, service: str | None, name: str | None,
         severity: str | None, before: datetime | None, limit: int = 100) -> dict:
    since = datetime.now(timezone.utc) - RANGES[range_key][0]
    conditions = [Event.ts >= since]
    for column, value in ((Event.tenant_id, tenant_id), (Event.service, service), (Event.name, name), (Event.severity, severity)):
        if value:
            conditions.append(column == value)
    page = conditions + ([Event.ts < before] if before else [])
    rows = db.scalars(select(Event).where(*page).order_by(Event.ts.desc(), Event.id).limit(limit + 1)).all()
    names = appdata.clinics(db)
    return {
        "total": db.scalar(select(func.count()).select_from(Event).where(*conditions)),
        "more": len(rows) > limit,
        "events": [{"ts": _iso(e.ts), "name": e.name, "severity": e.severity, "service": e.service,
                    "clinic": names.get(e.tenant_id or "", ""), "channel": e.channel, "error": e.error_code, "ref": e.ref,
                    "job": e.job, "ok": e.ok, "link": log_link(e.id)} for e in rows[:limit]],
        "names": sorted(db.scalars(select(Event.name).where(Event.ts >= since).distinct())),
        "services": sorted(db.scalars(select(Event.service).where(Event.ts >= since).distinct())),
        "clinics": [{"id": k, "name": v} for k, v in names.items()],
    }
