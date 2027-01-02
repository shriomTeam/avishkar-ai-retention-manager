from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import actions, patients, reports
from app.modules.rules import prediction
from app.modules.rules.service import run_rules
from app.modules.tenancy import get_tenant, money_text

router = APIRouter(tags=["intelligence"])

LEVELS = ("critical", "high", "watch")
BUCKETS = {"60-120": (60, 120), "120-180": (120, 180), "180+": (180, None)}


def _delta(now: int, before: int | None, lower_is_better: bool = True) -> dict | None:
    if before is None:
        return None
    d = now - before
    return {"text": f"{'↑' if d > 0 else '↓'} {abs(d)} since last week", "bad": (d > 0) == lower_is_better and d != 0}


@router.get("/at-risk")
def at_risk(level: str | None = None, p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    if level and level not in LEVELS:
        raise HTTPException(400, "Unknown level")
    now = datetime.now(timezone.utc)
    counts = patients.segment_counts(db, p.tenant_id)
    before = patients.snapshot_before(db, p.tenant_id, 7, now)
    rec, rev = reports.recovered_patients(db, p.tenant_id, now - timedelta(days=30), now)
    rows = patients.list_segment(db, p.tenant_id, "at_risk", level=level)
    open_ids = actions.patients_in_outreach(db, p.tenant_id)
    return {
        "metrics": {
            "critical": {"value": counts["critical"], "delta": _delta(counts["critical"], before and before["critical"])},
            "high": {"value": counts["high"], "delta": _delta(counts["high"], before and before["high"])},
            "watch": {"value": counts["watch"], "delta": _delta(counts["watch"], before and before["watch"])},
            "recovered": {"value": rec, "text": f"+{money_text(get_tenant(db, p.tenant_id), rev)} revenue"},
        },
        "rows": [{
            "patient_id": str(r.id), "name": r.full_name,
            "sub": " · ".join(x for x in (r.main_treatment, f"usually {r.primary_provider}" if r.primary_provider else None) if x),
            "score": r.risk_score, "level": r.risk_level, "signal": "; ".join(r.signals[:2]),
            "predicted": f"{r.predicted_lapse_days} days" if r.predicted_lapse_days is not None else "—",
            "ltv": float(r.ltv), "in_outreach": r.id in open_ids,
        } for r in rows],
    }


@router.get("/dormant")
def dormant(bucket: str | None = None, p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    if bucket and bucket not in BUCKETS:
        raise HTTPException(400, "Unknown bucket")
    now = datetime.now(timezone.utc)
    tenant = get_tenant(db, p.tenant_id)
    counts = patients.segment_counts(db, p.tenant_id)
    lo, hi = BUCKETS.get(bucket, (None, None))
    rows = patients.list_segment(db, p.tenant_id, "dormant", min_days=lo, max_days=hi, now=now)
    open_ids = actions.patients_in_outreach(db, p.tenant_id)
    all_dormant = patients.list_segment(db, p.tenant_id, "dormant", now=now, limit=100000)
    in_outreach = sum(1 for r in all_dormant if r.id in open_ids)
    est = prediction.estimates(db, tenant, all_dormant, now)
    cur = est.current
    rec, rev = reports.recovered_patients(db, p.tenant_id, now - timedelta(days=30), now)
    return {
        "metrics": {
            "total": {"value": counts["dormant"], "text": f"of {counts['total']:,} patients"},
            "estimate": {"value": round(cur.value, 2), "model": est.shown, "text": "next 90 days (estimate)",
                         **({"low": round(cur.low, 2), "high": round(cur.high, 2), "rate": round(cur.rate, 4)}
                            if est.shown == "new" else {})},
            "in_outreach": {"value": in_outreach,
                            "text": f"{round(100 * in_outreach / counts['dormant'])}% of dormant" if counts["dormant"] else "—"},
            "recovered": {"value": rec, "text": f"+{money_text(get_tenant(db, p.tenant_id), rev)} revenue"},
        },
        "rows": [{
            "patient_id": str(r.id), "name": r.full_name,
            "sub": " · ".join(x for x in (r.main_treatment, r.primary_provider) if x),
            "days": (now - r.last_visit_at).days if r.last_visit_at else None,
            "history": f"{r.visit_count} visits" + (f" · last was {r.main_treatment}" if r.main_treatment else ""),
            "ltv": float(r.ltv), "last_visit": r.last_visit_at.strftime("%d %b %Y") if r.last_visit_at else "—",
            "in_outreach": r.id in open_ids,
        } for r in rows],
    }


@router.post("/rules/run")
def run_now(p: Principal = Depends(require(perm.MESSAGES_SEND)), db: Session = Depends(get_db)):
    """The 'Run rules' button: score this clinic's patients again and create new actions."""
    new_ids = run_rules(db, get_tenant(db, p.tenant_id))
    db.commit()
    actions.request_analysis(new_ids)  # after commit, so the worker can see the rows
    return {"created": len(new_ids)}
