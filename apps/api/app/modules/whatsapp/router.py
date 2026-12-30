import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import audit
from app.modules.whatsapp import service

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])


class RateBody(BaseModel):
    country: str = Field(pattern=r"^[A-Za-z]{2}$")
    category: Literal["marketing", "utility", "authentication", "service"]
    currency: Literal["USD", "EUR", "GBP", "CHF", "CAD"]
    price: Decimal = Field(ge=0, le=100, max_digits=12, decimal_places=6)


def _out(r) -> dict:
    return {"id": str(r.id), "country": r.country, "category": r.category, "currency": r.currency, "price": float(r.price)}


@router.get("/report")
def get_report(month: str | None = Query(None, pattern=r"^20\d\d-(0[1-9]|1[0-2])$"),
               p: Principal = Depends(require(perm.REPORTS_VIEW)), db: Session = Depends(get_db)):
    return service.report(db, p.tenant_id, month, datetime.now(timezone.utc))


@router.get("/rates")
def get_rates(p: Principal = Depends(require(perm.REPORTS_VIEW)), db: Session = Depends(get_db)):
    return [_out(r) for r in service.list_rates(db, p.tenant_id)]


@router.put("/rates")
def put_rate(body: RateBody, p: Principal = Depends(require(perm.WHATSAPP_RATES)), db: Session = Depends(get_db)):
    row = service.set_rate(db, p.tenant_id, body.country.upper(), body.category, body.currency, body.price)
    audit.record(db, p.tenant_id, "settings_changed",
                 f"{p.email} set the WhatsApp {row.category} rate for {row.country} to {body.price} {row.currency}",
                 actor_type="user", actor_id=p.email)
    return _out(row)


@router.delete("/rates/{rate_id}")
def remove_rate(rate_id: uuid.UUID, p: Principal = Depends(require(perm.WHATSAPP_RATES)), db: Session = Depends(get_db)):
    if not service.delete_rate(db, p.tenant_id, rate_id):
        raise HTTPException(404, "Rate not found")
    audit.record(db, p.tenant_id, "settings_changed", f"{p.email} removed a WhatsApp rate", actor_type="user",
                 actor_id=p.email)
    return {"ok": True}
