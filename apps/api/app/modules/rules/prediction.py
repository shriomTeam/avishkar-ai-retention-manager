"""The Dormant recovery estimate from the clinic's data, old and new side by side, and how right it turned out to be.

Which one a clinic sees is a platform-admin switch per clinic (`recovery_estimate`: legacy | new). Both are computed
and recorded once a week, so the accuracy view can compare them with what the dormant patients actually spent.
Numbers only: no AI call.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules import patients, reports
from app.modules.patients import Patient
from app.modules.rules import recovery
from app.modules.rules.models import RecoveryPrediction
from app.modules.tenancy import Tenant, industry

MODELS = ("legacy", "new")
EVERY_DAYS = 7  # one recorded prediction a week per clinic


def shown_model(tenant: Tenant) -> str:
    v = (tenant.settings or {}).get("recovery_estimate")
    return v if v in MODELS else get_settings().recovery_estimate_default


def set_shown_model(db: Session, tenant: Tenant, model: str) -> bool:
    """Switch which estimate the clinic sees. Returns whether it changed."""
    if model not in MODELS:
        raise ValueError("Unknown estimate")
    if shown_model(tenant) == model:
        return False
    tenant.settings = {**(tenant.settings or {}), "recovery_estimate": model}
    db.flush()
    return True


@dataclass(frozen=True)
class Estimates:
    new: recovery.Estimate
    legacy: recovery.Estimate
    shown: str  # legacy | new

    @property
    def current(self) -> recovery.Estimate:
        return self.new if self.shown == "new" else self.legacy


def estimates(db: Session, tenant: Tenant, dormant: list[Patient], now: datetime) -> Estimates:
    cfg = recovery.industry_defaults(industry(tenant))
    override = (tenant.settings or {}).get("reactivation_rate")  # a clinic's own starting rate, when it set one
    prices = patients.visit_prices(db, tenant.id, "dormant", cfg.one_off)
    clinic = float(prices.clinic) if prices.clinic is not None else None
    rows = []
    for r in dormant:
        typical = prices.per_patient.get(r.id)
        if typical is not None:
            visit = float(typical)
        elif clinic is not None:
            visit = clinic
        elif r.id not in prices.one_off and r.visit_count:
            visit = float(r.ltv / r.visit_count)  # no priced visits at all: invoices only, and no one-off on file
        else:
            visit = None
        rows.append(recovery.DormantPatient(
            days_away=(now - r.last_visit_at).days if r.last_visit_at else 0,
            cadence_days=r.cadence_days, visits=r.visit_count, typical_visit=visit))
    contacted, recovered = reports.reactivation_history(db, tenant.id, now)
    new = recovery.estimate(rows, contacted, recovered, cfg, None, r0=float(override) if override is not None else None)
    legacy = recovery.legacy_estimate([float(r.ltv / max(r.visit_count, 1)) for r in dormant],
                                      float(override) if override is not None else recovery.LEGACY_RATE)
    return Estimates(new, legacy, shown_model(tenant))


def save_prediction(db: Session, tenant: Tenant, now: datetime | None = None) -> RecoveryPrediction | None:
    """Record this week's prediction. Does nothing when one was recorded in the last 7 days."""
    now = now or datetime.now(timezone.utc)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    recent = db.scalar(select(RecoveryPrediction.id).where(
        RecoveryPrediction.tenant_id == tenant.id, RecoveryPrediction.day > day - timedelta(days=EVERY_DAYS)))
    if recent:
        return None
    dormant = patients.list_segment(db, tenant.id, "dormant", now=now, limit=100000)
    e = estimates(db, tenant, dormant, now)
    row = RecoveryPrediction(
        tenant_id=tenant.id, day=day, industry=industry(tenant), shown=e.shown, dormant=len(dormant), rate=e.new.rate,
        new_value=_money(e.new.value), new_low=_money(e.new.low), new_high=_money(e.new.high),
        new_returners=e.new.returners, legacy_value=_money(e.legacy.value), legacy_returners=e.legacy.returners,
        patient_ids=[str(r.id) for r in dormant])
    db.add(row)
    db.flush()
    return row


def _money(v: float) -> Decimal:
    return Decimal(str(round(v, 2)))


def _error(predicted: float, actual: float) -> float | None:
    """Signed error as a share of the actual result: +0.25 means the prediction was 25% too high."""
    return None if actual == 0 else (predicted - actual) / actual


def accuracy(db: Session, now: datetime | None = None, tenant_ids: list[uuid.UUID] | None = None) -> list[dict]:
    """Every recorded prediction with what happened after it: completed visits by the patients who were dormant that
    day, in the 90 days that followed (so far, while the 90 days are not over)."""
    now = now or datetime.now(timezone.utc)
    stmt = select(RecoveryPrediction).order_by(RecoveryPrediction.day.desc())
    if tenant_ids is not None:
        stmt = stmt.where(RecoveryPrediction.tenant_id.in_(tenant_ids))
    out = []
    for p in db.scalars(stmt):
        end = min(p.day + timedelta(days=recovery.HORIZON_DAYS), now)
        returned, revenue = db.execute(text("""
            SELECT COUNT(DISTINCT a.patient_id), COALESCE(SUM(a.price), 0) FROM retention.appointments a
            WHERE a.tenant_id = :t AND a.status = 'closed' AND a.start_at > :s AND a.start_at <= :e
              AND a.patient_id = ANY(CAST(:ids AS uuid[]))"""),
            {"t": p.tenant_id, "s": p.day, "e": end, "ids": p.patient_ids}).one()
        revenue = float(revenue)
        done = now >= p.day + timedelta(days=recovery.HORIZON_DAYS)
        out.append({
            "tenant_id": str(p.tenant_id), "day": p.day.date().isoformat(), "industry": p.industry, "shown": p.shown,
            "dormant": p.dormant, "rate": p.rate, "complete": done,
            "days_elapsed": min(recovery.HORIZON_DAYS, max(0, (now - p.day).days)),
            "new": {"value": float(p.new_value), "low": float(p.new_low), "high": float(p.new_high),
                    "returners": round(p.new_returners, 1)},
            "legacy": {"value": float(p.legacy_value), "returners": round(p.legacy_returners, 1)},
            "actual": {"revenue": revenue, "returners": int(returned)},
            "error": {
                "new_value": _error(float(p.new_value), revenue) if done else None,
                "legacy_value": _error(float(p.legacy_value), revenue) if done else None,
                "new_returners": _error(p.new_returners, returned) if done else None,
                "legacy_returners": _error(p.legacy_returners, returned) if done else None,
                "in_range": (float(p.new_low) <= revenue <= float(p.new_high)) if done else None,
            },
        })
    return out


def accuracy_summary(rows: list[dict]) -> list[dict]:
    """Mean absolute error of each estimate by industry, over finished 90-day windows only."""
    by: dict[str, list[dict]] = {}
    for r in rows:
        if r["complete"]:
            by.setdefault(r["industry"], []).append(r)

    def mae(items: list[dict], key: str) -> float | None:
        vals = [abs(i["error"][key]) for i in items if i["error"][key] is not None]
        return sum(vals) / len(vals) if vals else None

    return [{
        "industry": ind, "predictions": len(items),
        "new_value_error": mae(items, "new_value"), "legacy_value_error": mae(items, "legacy_value"),
        "new_returners_error": mae(items, "new_returners"), "legacy_returners_error": mae(items, "legacy_returners"),
        "in_range": sum(1 for i in items if i["error"]["in_range"]) / len(items),
    } for ind, items in sorted(by.items())]
