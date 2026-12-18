import logging
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.modules import actions, audit, patients
from app.modules.patients import Features, Patient
from app.modules.rules.engine import Assessment, Thresholds, assess, priority, spend_percentiles
from app.modules.tenancy import Tenant, tenant_setting

log = logging.getLogger(__name__)
POSITIVE_DAILY_CAP = 5  # most Growth and most Upsell cards created in one daily run


def thresholds_for(tenant: Tenant) -> Thresholds:
    return Thresholds(
        dormant_days=int(tenant_setting(tenant, "dormant_days")),
        critical=int(tenant_setting(tenant, "risk_critical")),
        high=int(tenant_setting(tenant, "risk_high")),
        watch=int(tenant_setting(tenant, "risk_watch")),
        review_enabled=bool(tenant_setting(tenant, "review_url")),
    )


def _growth_or_upsell(p: Patient, f: Features, a: Assessment, th: Thresholds, treatment: str) -> dict | None:
    """Positive actions for patients who are not at risk. They have their own note colors in the design."""
    days = f.days_since_last_visit
    if a.segment not in ("active", "new") or days is None:
        return None
    # Growth: a loyal patient visited a few days ago. Ask for a review. (Needs a review link in Settings.)
    if th.review_enabled and 2 <= days <= 10 and f.visit_count >= 3 and f.consecutive_misses == 0 and (p.sms_opt_in or p.email_opt_in):
        return dict(kind="review_request", priority=50, badge_type="growth", badge_label="Growth", variant="growth",
                    context=f"Loyal patient · {f.visit_count} visits · last visit {days} days ago")
    # Upsell: a regular for one treatment, no membership, and a visit is booked soon. Mention it at check-in.
    if (f.visits_12m >= 3 and not f.has_active_membership and f.days_to_next_appt is not None
            and 0 <= f.days_to_next_appt <= 14):
        return dict(kind="membership_upsell", priority=55, badge_type="upsell", badge_label="Upsell", variant="upsell",
                    channel="in_person",
                    context=f"{f.visits_12m} {treatment} visits this year · not on a membership · next visit in {f.days_to_next_appt} days")
    return None


def _outreach_context(f: Features) -> str:
    treatment = f.main_treatment or "Last visit"
    if f.expiring_package_days is not None and f.expiring_package_days <= 14:
        n = f.expiring_package_sessions
        return (f"{f.expiring_package_name} · {n} session{'s' if n != 1 else ''} expire in {f.expiring_package_days} days")
    return f"{treatment} · {f.days_since_last_visit or 0} days since last visit · ${f.ltv:,.0f} LTV"


def score_patients(db: Session, tenant: Tenant, now: datetime | None = None) -> dict[str, int]:
    """Only label every patient (dormant, at risk, active), as run_rules does, without creating any card. Used right
    after an import so the Dormant and At-risk lists are current at once. Returns how many are in each label."""
    now = now or datetime.now(timezone.utc)
    th = thresholds_for(tenant)
    counts: dict[str, int] = {}
    for f in patients.iter_features(db, tenant.id, now):
        a = assess(f, th)
        patients.apply_assessment(db, f.patient_id, segment=a.segment, score=a.score, level=a.level,
                                  signals=a.signals, predicted_lapse_days=a.predicted_lapse_days)
        counts[a.segment] = counts.get(a.segment, 0) + 1
    patients.save_snapshot(db, tenant.id, now)
    return counts


def run_rules(db: Session, tenant: Tenant, now: datetime | None = None) -> list[uuid.UUID]:
    """Score every patient, create the Growth and Upsell cards, and fill the Today list.
    Returns ids of new actions (caller commits, then queues AI)."""
    now = now or datetime.now(timezone.utc)
    th = thresholds_for(tenant)
    features = patients.iter_features(db, tenant.id, now)
    by_id = patients.get_patients(db, tenant.id, [f.patient_id for f in features])
    percentiles = spend_percentiles({f.patient_id: f.ltv for f in features})

    positives, scored = [], {}
    for f in features:
        a = assess(f, th)
        patients.apply_assessment(db, f.patient_id, segment=a.segment, score=a.score, level=a.level,
                                  signals=a.signals, predicted_lapse_days=a.predicted_lapse_days)
        c = _growth_or_upsell(by_id[f.patient_id], f, a, th, f.main_treatment or "Last visit")
        if c:
            positives.append((by_id[f.patient_id], c))
        pr = priority(f, percentiles.get(f.patient_id, 0.0), th.dormant_days)
        if pr:
            scored[f.patient_id] = pr
    patients.save_snapshot(db, tenant.id, now)

    created: list[uuid.UUID] = []
    positives.sort(key=lambda pc: pc[1]["priority"], reverse=True)
    made = {"review_request": 0, "membership_upsell": 0}  # growth and upsell have their own small quota
    for patient, c in positives:
        if made[c["kind"]] >= POSITIVE_DAILY_CAP:
            continue
        action = actions.create_action(db, patient, **c)
        if action:
            created.append(action.id)
            made[c["kind"]] += 1
    db.flush()
    created += _fill_today(db, tenant, now, features, by_id, scored, percentiles, th)
    audit.record(db, tenant.id, "rules_run", f"Rules ran: {len(features)} patients scored, {len(created)} new actions",
                 status="sent", meta={"scored": len(features), "created": len(created)})
    return created


def _fill_today(db: Session, tenant: Tenant, now: datetime, features: list[Features], by_id: dict,
                scored: dict, percentiles: dict, th: Thresholds) -> list[uuid.UUID]:
    """Keep the Today list. Uncontacted patients carry over; empty places are filled with the next highest scores.

    A place that was never filled today (an empty or short list, then an import) may be filled again the same day.
    A place freed today by contacting, booking or skipping waits for tomorrow."""
    today = now.astimezone(ZoneInfo(tenant.timezone)).date()
    size = int(tenant_setting(tenant, "today_digest_size"))
    feat = {f.patient_id: f for f in features}
    actions.withdraw_untouched_legacy(db, tenant.id)
    actions.close_stale_sent(db, tenant.id, now - timedelta(days=actions.RETRY_AFTER_DAYS))

    # Contacted patients who then booked or came in move to Booked.
    for a in actions.contacted_unbooked(db, tenant.id, now):
        p, f = by_id.get(a.patient_id), feat.get(a.patient_id)
        if p is not None and f is not None and (f.has_future_appt or (p.last_visit_at and p.last_visit_at > a.sent_at)):
            a.booked_at = now

    # The list so far: drop who has booked or visited since, re-score the rest.
    keep = []
    for a in actions.open_today_cards(db, tenant.id):
        p, f = by_id.get(a.patient_id), feat.get(a.patient_id)
        if p is None or f is None or f.has_future_appt or (p.last_visit_at and p.last_visit_at > a.created_at):
            actions.withdraw(db, a)
            continue
        if a.source == "rules" and f.days_since_last_visit is not None and f.days_since_last_visit < th.dormant_days:
            actions.withdraw(db, a)  # Today is for dormant patients: this one visited too recently
            continue
        pr = scored.get(a.patient_id)
        if pr:
            a.score = a.priority = pr.score
            a.reason = pr.reason
            a.badge_type, a.badge_label = actions.urgency(pr.score)
        keep.append(a)

    # Growth and Upsell cards keep their reserved places in the list.
    reserved = min(len(actions.positive_kinds_waiting(db, tenant.id)), max(size - 1, 0))
    capacity = max(size - reserved, 0)
    state = actions.today_state(db, tenant.id)
    if state.day != today:  # first run of a new clinic day: whoever is still here carries over
        state.day, state.filled = today, len(keep)
        free = capacity - len(keep)
    else:
        free = min(capacity - state.filled, capacity - len(keep))
    free = max(free, 0)
    if free == 0:
        return []

    left_out = {a.patient_id for a in keep} | actions.patients_waiting_for_staff(db, tenant.id) | actions.skipped_patients(db, tenant.id)
    left_out |= actions.contacted_since(db, tenant.id, now - timedelta(days=actions.RETRY_AFTER_DAYS))
    ranked = sorted((pid for pid in scored if pid not in left_out),
                    key=lambda pid: (-scored[pid].score, -feat[pid].ltv, str(pid)))
    created: list[uuid.UUID] = []
    for pid in ranked:
        if len(created) >= free:
            break
        pr, f = scored[pid], feat[pid]
        action = actions.create_action(db, by_id[pid], "outreach", priority=pr.score, score=pr.score, reason=pr.reason,
                                       context=_outreach_context(f), cooldown_days=0, listed_on=today)
        if action:
            action.created_at = now  # the run's clock decides "since the patient was listed"
            created.append(action.id)
    state.filled += len(created)
    return created
