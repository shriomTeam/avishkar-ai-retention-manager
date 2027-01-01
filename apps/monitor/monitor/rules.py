"""Alert rules. Each rule is a question with a number staff can change. `evaluate` opens an alert when a rule starts
to fail and resolves it when it stops, so one problem gives one message at the start and one at the end."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, literal, select, text
from sqlalchemy.orm import Session

from monitor import appdata
from monitor.db import Alert, Event, RuleSetting, Sample

JOBS = ("sync", "rules")
JOB_NAMES = {"sync": "Clinic data sync", "rules": "Daily rules"}
APP_ERRORS = ("unhandled_error", "http_5xx", "container_error", "dispatch_failed", "job_start_failed")

WHATSAPP_ERRORS = {
    "account_restricted": "Meta restricted the account",
    "pin_required": "The two-step PIN is needed to finish the connection",
    "webhook_failed": "Meta did not confirm that messages come to this site",
    "webhook_elsewhere": "Meta sends this account's messages to another site",
    "webhook_retry": "Meta is not answering. The app tries again by itself",
}


@dataclass(frozen=True)
class Breach:
    scope: str  # clinic id, job name, queue name, or ""
    detail: str


@dataclass(frozen=True)
class Rule:
    key: str
    title: str
    severity: str  # critical | warning
    group: str
    unit: str  # what the threshold counts; empty when the rule has no number to change
    threshold: int
    window: int | None  # minutes, when the rule counts over a period
    find: Callable[[Session, datetime, int, int | None], list[Breach]]
    events: tuple[str, ...] = ()  # checked at once when one of these arrives, not only every minute
    email: bool = False  # email on by default
    prefix: str = ""  # "more than" for rules that count


def _since(now: datetime, window: int | None) -> datetime:
    return now - timedelta(minutes=window or 15)


def _down(name: str, label: str):
    def find(db: Session, now: datetime, threshold: int, window) -> list[Breach]:
        last = db.scalars(select(Sample.value).where(Sample.name == f"health:{name}", Sample.ts >= now - timedelta(hours=1))
                          .order_by(Sample.ts.desc()).limit(threshold)).all()
        if len(last) == threshold and not any(last):
            return [Breach("", f"{label} did not answer. Failed checks in a row: {threshold}")]
        return []
    return find


def _count_events(names: tuple[str, ...], what: str, per_clinic: bool = False):
    def find(db: Session, now: datetime, threshold: int, window) -> list[Breach]:
        scope = func.coalesce(Event.tenant_id, "") if per_clinic else literal("")
        q = select(scope.label("scope"), func.count().label("n")).select_from(Event).where(
            Event.name.in_(names), Event.ts >= _since(now, window))
        if per_clinic:
            q = q.group_by(scope)
        return [Breach(r.scope, f"{what} in {window} minutes: {r.n}") for r in db.execute(q) if r.n > threshold]
    return find


def _failed(channel: str, what: str):
    def find(db: Session, now: datetime, threshold: int, window) -> list[Breach]:
        counts = appdata.failed_messages(db, channel, _since(now, window))
        return [Breach(t, f"Failed {what} in {window} minutes: {n}") for t, n in counts.items() if n > threshold]
    return find


def _whatsapp_down(db: Session, now: datetime, threshold: int, window) -> list[Breach]:
    out = []
    for tenant, (state, error) in appdata.whatsapp_broken(db, now).items():
        if state == "needs_reconnect":
            detail = "The clinic must connect WhatsApp again"
        else:  # "needs_attention" has many causes: the app's error code says which
            detail = WHATSAPP_ERRORS.get(error, f"The connection to Meta is not finished ({error or 'no code'})")
        out.append(Breach(tenant, detail))
    return out


def _stuck(kind: str, what: str):
    def find(db: Session, now: datetime, threshold: int, window) -> list[Breach]:
        return [Breach(t, f"{what} more than {threshold} minutes: {n}")
                for t, n in appdata.stuck(db, kind, now, threshold).items()]
    return find


def _job_failed(db: Session, now: datetime, threshold: int, window) -> list[Breach]:
    out = []
    for job in JOBS:
        last = db.scalar(select(Event).where(Event.name == "job_finished", Event.job == job).order_by(Event.ts.desc()).limit(1))
        if last is not None and last.ok is False:
            out.append(Breach(job, f"The last {job} job failed"))
    return out


def _job_missed(db: Session, now: datetime, threshold: int, window) -> list[Breach]:
    out = []
    for job in JOBS:
        first, last_ok = db.execute(select(func.min(Event.ts), func.max(Event.ts).filter(Event.ok.is_(True)))
                                    .where(Event.name == "job_finished", Event.job == job)).one()
        since = last_ok or first  # never seen: not reported (a new install has no history)
        if since is not None and now - since > timedelta(hours=threshold):
            out.append(Breach(job, f"No successful {job} job for more than {threshold} hours"))
    return out


def _queue_depth(db: Session, now: datetime, threshold: int, window) -> list[Breach]:
    rows = db.execute(select(Sample.name, Sample.value).where(Sample.name.like("queue:%"), Sample.ts >= now - timedelta(minutes=10))
                      .distinct(Sample.name).order_by(Sample.name, Sample.ts.desc()))
    return [Breach(r.name.removeprefix("queue:"), f"Tasks waiting: {int(r.value)}") for r in rows if r.value > threshold]


RULES: dict[str, Rule] = {r.key: r for r in (
    Rule("api_down", "API is down", "critical", "Health", "failed checks in a row", 3, None, _down("api", "The API"), email=True),
    Rule("web_down", "Web app is down", "critical", "Health", "failed checks in a row", 3, None, _down("web", "The web app"), email=True),
    Rule("worker_down", "Worker is down", "critical", "Health", "failed checks in a row", 3, None, _down("worker", "The worker"), email=True),
    Rule("sms_failures", "SMS sending is failing", "critical", "Messages", "failures", 5, 15, _failed("sms", "texts"),
         events=("send_failed", "delivery_failed"), email=True, prefix="more than"),
    Rule("email_failures", "Email sending is failing", "critical", "Messages", "failures", 10, 15, _failed("email", "emails"),
         events=("send_failed", "delivery_failed"), email=True, prefix="more than"),
    Rule("whatsapp_failures", "WhatsApp sending is failing", "critical", "Messages", "failures", 5, 15,
         _failed("whatsapp", "WhatsApp messages"), events=("send_failed", "delivery_failed"), email=True, prefix="more than"),
    Rule("whatsapp_down", "WhatsApp is not connected", "critical", "Messages", "", 0, None, _whatsapp_down,
         events=("whatsapp_disconnected", "whatsapp_reconnected"), email=True),
    Rule("whatsapp_templates", "WhatsApp template failed or stopped", "warning", "Messages", "failures", 0, 60,
         _count_events(("whatsapp_template_failed", "whatsapp_template_stopped"), "Template problems", per_clinic=True),
         events=("whatsapp_template_failed", "whatsapp_template_stopped"), prefix="more than"),
    Rule("send_unconfirmed", "Messages sent without confirmation", "warning", "Messages", "messages", 0, 60,
         _count_events(("send_unconfirmed",), "Sends with no confirmation", per_clinic=True),
         events=("send_unconfirmed",), prefix="more than"),
    Rule("send_retries", "Message provider is not answering", "warning", "Messages", "retries", 10, 15,
         _count_events(("send_retry",), "Sends retried"), events=("send_retry",), prefix="more than"),
    Rule("late_sends", "Approved messages are not going out", "critical", "Queues", "minutes late", 15, None,
         _stuck("late_sends", "Approved messages waiting")),
    Rule("ai_stuck", "AI drafts are not being written", "warning", "Queues", "minutes waiting", 15, None,
         _stuck("ai_stuck", "Cards waiting for a draft")),
    Rule("replies_stuck", "Patient replies are not being read", "critical", "Queues", "minutes waiting", 10, None,
         _stuck("replies_stuck", "Patient replies waiting")),
    Rule("queue_depth", "Task queue is very long", "warning", "Queues", "tasks", 200, None, _queue_depth, prefix="more than"),
    Rule("ai_failures", "AI is failing", "warning", "AI", "failures", 5, 30,
         _count_events(("ai_failed",), "Failed AI calls"), events=("ai_failed",), prefix="more than"),
    Rule("job_failed", "Background job failed", "critical", "Jobs", "", 0, None, _job_failed, events=("job_finished",), email=True),
    Rule("job_missed", "Background job did not run", "critical", "Jobs", "hours without success", 26, None, _job_missed, events=("job_finished",), email=True),
    Rule("sync_failed", "Clinic data sync failed", "warning", "Jobs", "failures", 0, 60,
         _count_events(("sync_failed",), "Failed syncs", per_clinic=True), events=("sync_failed",), prefix="more than"),
    Rule("webhook_errors", "Incoming webhooks are failing", "warning", "Errors", "errors", 10, 15,
         _count_events(("webhook_rejected", "webhook_event_failed"), "Failed webhook calls"),
         events=("webhook_rejected", "webhook_event_failed"), prefix="more than"),
    Rule("app_errors", "The app has many errors", "critical", "Errors", "errors", 5, 15,
         _count_events(APP_ERRORS, "Errors"), events=APP_ERRORS, prefix="more than"),
)}


def settings_for(db: Session) -> dict[str, RuleSetting]:
    """Saved settings, with a row added for any rule that has none yet."""
    saved = {s.key: s for s in db.scalars(select(RuleSetting))}
    for key, rule in RULES.items():
        if key not in saved:
            saved[key] = RuleSetting(key=key, threshold=rule.threshold, window_minutes=rule.window, enabled=True,
                                     slack=True, email=rule.email)
            db.add(saved[key])
    db.flush()
    return saved


def rules_for_event(name: str) -> list[str]:
    return [r.key for r in RULES.values() if name in r.events]


def evaluate(db: Session, now: datetime, only: list[str] | None = None) -> None:
    """Open and resolve alerts. One evaluation at a time, so two requests cannot open the same alert."""
    db.execute(text("select pg_advisory_xact_lock(hashtext('monitor-evaluate'))"))
    settings = settings_for(db)
    names: dict[str, str] | None = None
    for key, rule in RULES.items():
        if only is not None and key not in only:
            continue
        cfg = settings[key]
        open_alerts = {a.scope: a for a in db.scalars(select(Alert).where(Alert.rule_key == key, Alert.resolved_at.is_(None)))}
        breaches = rule.find(db, now, cfg.threshold, cfg.window_minutes) if cfg.enabled else []
        for breach in breaches:
            alert = open_alerts.pop(breach.scope, None)
            if alert is not None:
                alert.detail = breach.detail
                continue
            names = {**appdata.clinics(db), **JOB_NAMES} if names is None else names
            db.add(Alert(rule_key=key, scope=breach.scope, scope_label=names.get(breach.scope, breach.scope),
                         severity=rule.severity, title=rule.title, detail=breach.detail, opened_at=now,
                         open_sent=[], resolve_sent=[]))
        for alert in open_alerts.values():  # no longer true
            alert.resolved_at = now
            if not cfg.enabled:
                alert.open_done = alert.resolve_done = True  # turned off by a person: no "resolved" message
    db.flush()
