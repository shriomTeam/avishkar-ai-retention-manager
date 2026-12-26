from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules.reports import service

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("")
def get_report(days: int = Query(30, ge=7, le=365), p: Principal = Depends(require(perm.REPORTS_VIEW)),
               db: Session = Depends(get_db)):
    return service.summary(db, p.tenant_id, days)
