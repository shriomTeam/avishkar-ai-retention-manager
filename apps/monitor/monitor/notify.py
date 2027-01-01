"""Slack and email. Sent inside the request (Cloud Run gives no CPU after it), retried by the next check."""

import logging
from datetime import datetime, timedelta

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from monitor.config import get_settings
from monitor.db import Alert, Recipient
from monitor.rules import settings_for

log = logging.getLogger(__name__)
GIVE_UP_AFTER = timedelta(hours=1)
# The last list read, so the "database is down" email still reaches the people added on the Alerts page.
_saved: list[str] = []


def recipients(db: Session | None = None) -> list[str]:
    """Everyone who gets alert email. Without a session, uses the list read last."""
    global _saved
    if db is not None:
        _saved = list(db.scalars(select(Recipient.email).order_by(Recipient.email)))
    fixed = get_settings().fixed_recipients
    return fixed + [e for e in _saved if e not in fixed]


def send_slack(message: str) -> None:
    httpx.post(get_settings().slack_url, json={"text": message}, timeout=8).raise_for_status()


def send_email(subject: str, message: str) -> None:
    s = get_settings()
    httpx.post("https://api.sendgrid.com/v3/mail/send", timeout=8,
               headers={"Authorization": f"Bearer {s.sendgrid_api_key}"},
               json={"personalizations": [{"to": [{"email": e} for e in recipients()]}],
                     "from": {"email": s.sendgrid_from_email, "name": "Retention monitor"},
                     "subject": subject, "content": [{"type": "text/plain", "value": message}]}).raise_for_status()


def channels_ready(db: Session | None = None) -> list[str]:
    s = get_settings()
    return (["slack"] if s.slack_url else []) + (["email"] if s.email_ready and recipients(db) else [])


def deliver(channel: str, subject: str, message: str) -> str | None:
    """None on success, else a short reason. The reason never holds the webhook address or the API key."""
    try:
        send_slack(message) if channel == "slack" else send_email(subject, message)
    except httpx.HTTPStatusError as exc:
        return f"{channel}: HTTP {exc.response.status_code}"
    except Exception as exc:  # noqa: BLE001 - an alert channel must never break the check
        return f"{channel}: {type(exc).__name__}"
    return None


def tagged(title: str) -> str:
    cell = get_settings().cell
    return f"[{cell}] {title}" if cell else title


def compose(alert: Alert, resolved: bool) -> tuple[str, str]:
    where = f" · {alert.scope_label}" if alert.scope_label else ""
    head = tagged(f"{'RESOLVED' if resolved else alert.severity.upper()}: {alert.title}{where}")
    return head, f"{head}\n{alert.detail}\n{get_settings().public_url}/#alerts"


def send_pending(db: Session, now: datetime) -> int:
    """Tell people about new and finished alerts. Returns how many messages went out."""
    configured = channels_ready(db)
    settings = settings_for(db)
    alerts = db.scalars(select(Alert).where(or_(Alert.open_done.is_(False),
                                                Alert.resolved_at.is_not(None) & Alert.resolve_done.is_(False)))
                        .order_by(Alert.id).with_for_update(skip_locked=True)).all()
    count = 0
    for alert in alerts:
        cfg = settings.get(alert.rule_key)
        wanted = [c for c in configured if cfg is None or getattr(cfg, c)]
        for resolved in (False, True):
            if resolved and alert.resolved_at is None:
                continue
            if (alert.resolve_done if resolved else alert.open_done):
                continue
            sent = list(alert.resolve_sent if resolved else alert.open_sent)
            # "Resolved" goes only to channels that heard about the start.
            targets = [c for c in wanted if not resolved or c in alert.open_sent]
            subject, message = compose(alert, resolved)
            errors = []
            for channel in [c for c in targets if c not in sent]:
                error = deliver(channel, subject, message)
                if error:
                    errors.append(error)
                    log.warning("alert %s not delivered: %s", alert.id, error)
                else:
                    sent.append(channel)
                    count += 1
            started = alert.resolved_at if resolved else alert.opened_at
            done = not errors or now - started > GIVE_UP_AFTER
            if resolved:
                alert.resolve_sent, alert.resolve_done = sent, done
            else:
                alert.open_sent, alert.open_done = sent, done
            alert.notify_error = "; ".join(errors)[:200] or (None if configured else "No alert channel is set up")
    db.flush()
    return count
