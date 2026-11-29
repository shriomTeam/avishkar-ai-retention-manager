import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.modules import actions, audit, patients
from app.modules.patients import Features, Patient
from app.modules.rules.engine import Assessment, Thresholds, assess
from app.modules.tenancy import Tenant, tenant_setting

log = logging.getLogger(__name__)
MAX_DORMANT_DAYS = 365  # beyond this a patient is too cold for automatic outreach
POSITIVE_DAILY_CAP = 5  # most Growth and most Upsell cards created in one daily run


def thresholds_for(tenant: Tenant) -> Thresholds:
    return Thresholds(
        dormant_days=int(tenant_setting(tenant, "dormant_days")),
        critical=int(tenant_setting(tenant, "risk_critical")),
        high=int(tenant_setting(tenant, "risk_high")),
        watch=int(tenant_setting(tenant, "risk_watch")),
        review_enabled=bool(tenant_setting(tenant, "review_url")),
    )


def _candidate(p: Patient, f: Features, a: Assessment, th: Thresholds) -> dict | None:
    """Pick the single best action for a patient, or None."""
    days = f.days_since_last_visit or 0
    treatment = f.main_treatment or "Last visit"
    ltv = f"${f.ltv:,.0f} LTV"
    options = []
    if f.expiring_package_days is not None and f.expiring_package_days <= th.package_days:
        options.append(dict(kind="package_expiry", priority=75,
                            context=f"{f.expiring_package_name} · {f.expiring_package_sessions} "
                                    f"session{'s' if f.expiring_package_sessions != 1 else ''} expire in "
                                    f"{f.expiring_package_days} days"))
    if a.segment == "at_risk" and a.level in ("critical", "high"):
        gap = f" · overdue by {days - f.cadence_days} days" if f.cadence_days and days > f.cadence_days else ""
        options.append(dict(kind="recall", priority=a.score, badge_type=a.level, badge_label=a.level.title(),
                            context=f"{treatment}{gap} · {ltv}"))
    if a.segment == "dormant" and days <= MAX_DORMANT_DAYS:
        options.append(dict(kind="reactivation", priority=min(int(f.ltv / 40), 85),
                            context=f"{treatment} · {days} days since last visit · {ltv}"))
    best = max(options, key=lambda o: o["priority"]) if options else None
    return best or _growth_or_upsell(p, f, a, th, treatment)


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


def run_rules(db: Session, tenant: Tenant, now: datetime | None = None) -> list[uuid.UUID]:
    """Score every patient and create new actions. Returns ids of new actions (caller commits, then queues AI)."""
    now = now or datetime.now(timezone.utc)
    th = thresholds_for(tenant)
    features = patients.iter_features(db, tenant.id, now)
    by_id = patients.get_patients(db, tenant.id, [f.patient_id for f in features])

    candidates = []
    for f in features:
        a = assess(f, th)
        patients.apply_assessment(db, f.patient_id, segment=a.segment, score=a.score, level=a.level,
                                  signals=a.signals, predicted_lapse_days=a.predicted_lapse_days)
        c = _candidate(by_id[f.patient_id], f, a, th)
        if c:
            candidates.append((by_id[f.patient_id], c))
    patients.save_snapshot(db, tenant.id, now)

    limit = int(tenant_setting(tenant, "daily_new_actions_limit"))
    candidates.sort(key=lambda pc: pc[1]["priority"], reverse=True)
    created: list[uuid.UUID] = []
    made = {"urgent": 0, "review_request": 0, "membership_upsell": 0}  # growth and upsell have their own small quota
    caps = {"urgent": limit, "review_request": POSITIVE_DAILY_CAP, "membership_upsell": POSITIVE_DAILY_CAP}
    for patient, c in candidates:
        tier = c["kind"] if c["kind"] in ("review_request", "membership_upsell") else "urgent"
        if made[tier] >= caps[tier]:
            continue
        action = actions.create_action(db, patient, **c)
        if action:
            created.append(action.id)
            made[tier] += 1
    audit.record(db, tenant.id, "rules_run", f"Rules ran: {len(features)} patients scored, {len(created)} new actions",
                 status="sent", meta={"scored": len(features), "created": len(created)})
    return created
