from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import patients
from app.modules.audit import service
from app.modules.tenancy import get_tenant

router = APIRouter(prefix="/audit", tags=["audit"])


def _names(db: Session, tenant_id, events) -> dict:
    ids = list({e.patient_id for e in events if e.patient_id})
    return {pid: p.full_name for pid, p in patients.get_patients(db, tenant_id, ids).items()}


@router.get("")
def list_events(
    group: str | None = None,
    days: int = Query(7, ge=1, le=365),
    p: Principal = Depends(require(perm.AUDIT_VIEW)),
    db: Session = Depends(get_db),
):
    events = service.query(db, p.tenant_id, group, days)
    names = _names(db, p.tenant_id, events)
    return [
        {"id": e.id, "ts": e.ts.isoformat(), "summary": service.display(e, names), "status": e.status,
         "event_type": e.event_type, "actor": e.actor_id or ("System" if e.actor_type == "system" else "—")}
        for e in events
    ]


@router.get("/export.csv")
def export_csv(group: str | None = None, days: int = Query(30, ge=1, le=365),
               p: Principal = Depends(require(perm.AUDIT_EXPORT)), db: Session = Depends(get_db)):
    events = service.query(db, p.tenant_id, group, days, limit=10000)
    return Response(service.to_csv(events, _names(db, p.tenant_id, events)), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="audit-log.csv"'})


@router.get("/export.pdf")
def export_pdf(group: str | None = None, days: int = Query(30, ge=1, le=365),
               p: Principal = Depends(require(perm.AUDIT_EXPORT)), db: Session = Depends(get_db)):
    events = service.query(db, p.tenant_id, group, days, limit=2000)
    title = f"Audit report - {get_tenant(db, p.tenant_id).name} - last {days} days"
    return Response(service.to_pdf(events, title, _names(db, p.tenant_id, events)), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="audit-report.pdf"'})
