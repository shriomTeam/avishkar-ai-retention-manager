"""Local demo history, so At-risk, Dormant and Reports have data to look at. LOCAL ONLY.

Run after a sync:  docker compose run --rm -e APP_MODE=job -e JOB=demo api python -m app.entrypoint
Another clinic:    add -e DEMO_OWNER_EMAIL=owner@lumen.test (default: the first clinic)
Full reset:        add -e DEMO_RESET=1 to wipe every card, message and outcome of that clinic first
                   (patients and their visit history stay)

What it writes for the first clinic (all rows tagged source="demo"; running again replaces them):
- past outreach (actions sent 1-8 weeks ago, with SMS/email messages and some replies), placed just before real
  bookings in the synced data, so the normal attribution code links them -> Reports shows recovered revenue;
- outreach that did not lead to a booking, and a few skipped drafts -> realistic conversion and quality numbers;
- then the rules job scores every patient -> At-risk, Dormant and Today fill in;
- risk snapshots for the last two weeks -> the "change since last week" numbers.
Nothing is sent: messages are database rows with provider "mock".
"""

import logging
import os
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.modules import patients, reports
from app.modules.actions import Action, Outbox
from app.modules.outreach import Message
from app.modules.reports.models import Outcome
from app.modules.tenancy import Tenant, list_users

log = logging.getLogger(__name__)

TEMPLATES = {
    "reactivation": ("We miss you at {clinic}", "Hi {first}, it has been a while since your last {treatment}. "
                     "We'd love to see you again - reply or book here and we'll find a time that works."),
    "recall": ("Time for your next {treatment}", "Hi {first}, you're about due for your next {treatment}. "
               "Want us to hold your usual time with {provider}?"),
    "package_expiry": ("Your package sessions", "Hi {first}, you still have sessions left on your package. "
                       "Book soon so none of them expire."),
    "service_recovery": ("Checking in", "Hi {first}, we noticed your last visit didn't go as planned. "
                         "Can we make it right? Reply and our manager will call you."),
}
REPLIES = ["Yes please, Tuesday works", "Can I come in next week?", "Thanks! Booking now", "What times do you have?",
           "Not right now, maybe next month"]


def _reset(db, tenant_id) -> int:
    """Wipe every card, message, outcome and outbox row of the clinic (local demo only)."""
    ids = select(Action.id).where(Action.tenant_id == tenant_id)
    db.execute(delete(Outcome).where(Outcome.tenant_id == tenant_id))
    db.execute(delete(Message).where(Message.tenant_id == tenant_id))
    db.execute(delete(Outbox).where(Outbox.action_id.in_(ids)))
    n = db.execute(delete(Action).where(Action.tenant_id == tenant_id)).rowcount
    db.execute(delete(patients.RiskSnapshot).where(patients.RiskSnapshot.tenant_id == tenant_id))
    db.flush()
    return n


def _clean(db, tenant_id) -> None:
    demo_ids = select(Action.id).where(Action.tenant_id == tenant_id, Action.source == "demo")
    db.execute(delete(Outcome).where(Outcome.action_id.in_(demo_ids)))
    db.execute(delete(Message).where(Message.action_id.in_(demo_ids)))
    db.execute(delete(Action).where(Action.id.in_(demo_ids)))
    # Unreviewed drafts from an earlier demo run; the rules job makes them again, so reruns don't stack.
    db.execute(delete(Action).where(Action.tenant_id == tenant_id, Action.source == "rules",
                                    Action.status.in_(("pending_ai", "awaiting_approval")),
                                    ~Action.id.in_(select(Message.action_id).where(Message.action_id.is_not(None)))))
    db.flush()


def _outreach(db, rng, tenant, owner, p, kind, sent_at, *, replied: bool, status: str = "done") -> Action:
    subject, body = TEMPLATES[kind]
    channel = "sms" if p.sms_opt_in and p.phone and rng.random() < 0.75 else "email"
    text = body.format(first=p.first_name or "there", treatment=(p.main_treatment or "treatment").lower(),
                       provider=p.primary_provider or "your provider", clinic=tenant.name)
    if channel == "sms":
        text += " Reply STOP to opt out."
    edited = rng.random() < 0.2
    a = Action(tenant_id=tenant.id, patient_id=p.id, kind=kind, source="demo", channel=channel, status=status,
               priority=rng.randint(40, 95), context="Demo history", action_text=f"{kind.replace('_', ' ').title()} outreach",
               draft_subject=subject.format(clinic=tenant.name, treatment=p.main_treatment or "visit"),
               draft_body=text, ai_model="demo-template", edited=edited,
               approved_by=owner, approved_at=sent_at - timedelta(minutes=rng.randint(5, 240)),
               sent_at=sent_at, completed_at=sent_at, created_at=sent_at - timedelta(hours=rng.randint(6, 30)))
    db.add(a)
    db.flush()
    db.add(Message(tenant_id=tenant.id, patient_id=p.id, action_id=a.id, channel=channel, direction="out",
                   body=text, subject=a.draft_subject if channel == "email" else None, provider="mock",
                   provider_message_id=f"demo-{a.id}", status="delivered", idempotency_key=f"demo-{a.id}",
                   created_at=sent_at))
    if replied:
        when = sent_at + timedelta(hours=rng.randint(1, 20))
        a.replied_at = when
        db.add(Message(tenant_id=tenant.id, patient_id=p.id, action_id=a.id, channel=channel, direction="in",
                       body=rng.choice(REPLIES), provider="mock", status="received", created_at=when))
    return a


def _tenant(db) -> Tenant:
    from app.modules.tenancy.service import get_user_by_email

    email = os.environ.get("DEMO_OWNER_EMAIL", "").strip().lower()
    if email:
        user = get_user_by_email(db, email)
        if user is None:
            raise SystemExit(f"no user {email}")
        return db.get(Tenant, user.tenant_id)
    tenant = db.scalar(select(Tenant).order_by(Tenant.created_at).limit(1))
    if tenant is None:
        raise SystemExit("no clinic yet: run the seed first")
    return tenant


def seed_history(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    rng = random.Random(7)
    with SessionLocal() as db:
        tenant = _tenant(db)
        owner = next((u.email for u in list_users(db, tenant.id) if u.role == "owner"), "owner@demo")
        if os.environ.get("DEMO_RESET") == "1":
            log.info("reset: removed %s cards and their messages", _reset(db, tenant.id))
        _clean(db, tenant.id)
        patients.recompute_stats(db, tenant.id, now)

        # 1. Outreach that led to a booking: put the message 1-4 days before a real booking in the last 8 weeks.
        appts = db.scalars(select(patients.Appointment).where(
            patients.Appointment.tenant_id == tenant.id, patients.Appointment.status.in_(("closed", "booked")),
            patients.Appointment.start_at > now - timedelta(days=56),
        ).order_by(patients.Appointment.start_at)).all()
        used: set = set()
        converted = 0
        # About 35 recovered bookings a month whatever the clinic size (a small clinic gets up to 55% of bookings).
        p_convert = min(0.55, 70 / max(len(appts), 1))
        for ap in appts:
            booked = ap.booked_at or ap.start_at
            sent_at = booked - timedelta(days=rng.randint(1, 4), hours=rng.randint(0, 8))
            if ap.patient_id in used or sent_at > now or sent_at < now - timedelta(days=60) or rng.random() > p_convert:
                continue
            if ap.status == "booked" and rng.random() < 0.7:
                continue  # most recovered visits have already happened, so revenue shows
            p = db.get(patients.Patient, ap.patient_id)
            kind = rng.choices(["recall", "reactivation", "package_expiry", "service_recovery"], [5, 3, 2, 1])[0]
            _outreach(db, rng, tenant, owner, p, kind, sent_at, replied=rng.random() < 0.6)
            used.add(ap.patient_id)
            converted += 1

        # 2. Outreach with no booking yet, mostly to patients who have been away a long time.
        quiet = [p for p in db.scalars(select(patients.Patient).where(patients.Patient.tenant_id == tenant.id))
                 if p.id not in used and p.last_visit_at and p.last_visit_at < now - timedelta(days=75)]
        rng.shuffle(quiet)
        # Sized so about 30% of messages lead to a booking and about a third get a reply (SMS benchmarks).
        n_quiet = min(max(len(quiet) // 2, 1), 3 * converted + 10)
        for p in quiet[:n_quiet]:
            sent_at = now - timedelta(days=rng.randint(2, 58), hours=rng.randint(0, 10))
            _outreach(db, rng, tenant, owner, p, "reactivation", sent_at, replied=rng.random() < 0.25)
            used.add(p.id)

        # 3. A few drafts staff skipped.
        for p in quiet[n_quiet: n_quiet + 6]:
            at = now - timedelta(days=rng.randint(3, 25))
            db.add(Action(tenant_id=tenant.id, patient_id=p.id, kind="reactivation", source="demo", channel="sms",
                          status="skipped", skipped_by=owner, draft_body="(skipped demo draft)",
                          ai_model="demo-template", created_at=at, completed_at=at))

        linked = reports.attribute_outcomes(db, tenant.id)
        db.commit()
        return {"tenant": tenant.name, "tenant_id": tenant.id, "converted_outreach": converted, "other_outreach": len(used) - converted,
                "outcomes": linked}


def seed_snapshots(now: datetime | None = None) -> None:
    """Pretend counts for 7 and 14 days ago, a little worse than today, so trends show."""
    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        tenant = _tenant(db)
        today = patients.segment_counts(db, tenant.id)
        for days, bump in ((14, 3), (7, 2)):
            day = (now - timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
            snap = db.scalar(select(patients.RiskSnapshot).where(
                patients.RiskSnapshot.tenant_id == tenant.id, patients.RiskSnapshot.day == day))
            if snap is None:
                snap = patients.RiskSnapshot(tenant_id=tenant.id, day=day)
                db.add(snap)
            snap.critical, snap.high = today["critical"] + bump, today["high"] + bump - 1
            snap.watch, snap.dormant = max(today["watch"] - 1, 0), today["dormant"] + bump
        patients.save_snapshot(db, tenant.id, now)
        db.commit()


def run() -> int:
    if get_settings().env != "local":
        log.error("the demo job writes fake history and only runs with ENV=local")
        return 2
    from app.orchestration import run_rules_job

    history = seed_history()
    log.info("demo history: %s", history)
    log.info("rules: %s new actions", run_rules_job(history["tenant_id"]))
    seed_snapshots()
    return 0
