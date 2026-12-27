from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules.reports import monthly, service

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("")
def get_report(days: int = Query(30, ge=7, le=365), p: Principal = Depends(require(perm.REPORTS_VIEW)),
               db: Session = Depends(get_db)):
    return service.summary(db, p.tenant_id, days)


@router.get("/monthly")
def get_month(month: str | None = Query(None, pattern=r"^20\d\d-(0[1-9]|1[0-2])$"),
              p: Principal = Depends(require(perm.REPORTS_VIEW)), db: Session = Depends(get_db)):
    return monthly.monthly(db, p.tenant_id, month)
