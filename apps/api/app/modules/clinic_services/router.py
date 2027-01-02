"""Services page: the clinic's one list of services. Staff add them by hand or upload a file; Nurture, admin criteria
and templates all read this list."""

import time
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import audit, imports
from app.modules.clinic_services import service
from app.modules.tenancy import get_tenant

router = APIRouter(prefix="/services", tags=["services"])

MAX_FILE_BYTES = 5 * 1024 * 1024


def _handle(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.ServiceError as exc:
        raise HTTPException(400, str(exc)) from None
    except LookupError:
        raise HTTPException(404, "Not found") from None


def _changed(db: Session, tenant) -> None:
    from app.orchestration import services_changed  # it wires several modules; imported here to avoid a cycle

    services_changed(db, tenant)


class ServiceBody(BaseModel):
    name: str | None = Field(default=None, max_length=300)
    category: str | None = Field(default=None, max_length=300)
    family: str | None = Field(default=None, max_length=200)
    interval_days: int | None = Field(default=None, ge=1, le=service.MAX_DAYS)
    is_addon: bool | None = None
    enabled: bool | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=service.MAX_MINUTES)
    price: float | None = Field(default=None, ge=0, lt=1_000_000)
    notes: str | None = Field(default=None, max_length=1000)


@router.get("")
def list_services(p: Principal = Depends(require(perm.PATIENTS_VIEW)), db: Session = Depends(get_db)):
    return {"services": service.list_services(db, p.tenant_id),
            "last_upload": next(iter(imports.list_logs(db, p.tenant_id, kind="services", limit=1)), None)}


@router.post("", status_code=201)
def create(body: ServiceBody, p: Principal = Depends(require(perm.TEMPLATES_MANAGE)), db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    row = _handle(service.create_service, db, tenant, body.model_dump(exclude_unset=True))
    _changed(db, tenant)
    audit.record(db, p.tenant_id, "service_added", f"{p.email} added the service {row['name'][:80]}",
                 actor_type="user", actor_id=p.email, meta={k: v for k, v in row.items() if k in ("interval_days", "is_addon")})
    return row


@router.put("/{service_id}")
def update(service_id: uuid.UUID, body: ServiceBody, p: Principal = Depends(require(perm.TEMPLATES_MANAGE)),
           db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    values = body.model_dump(exclude_unset=True)
    row = _handle(service.update_service, db, tenant, service_id, values)
    _changed(db, tenant)
    audit.record(db, p.tenant_id, "service_changed", f"{p.email} changed the service {row['name'][:80]}",
                 actor_type="user", actor_id=p.email, meta={k: v for k, v in values.items() if k != "notes"})
    return row


@router.delete("/{service_id}")
def delete(service_id: uuid.UUID, p: Principal = Depends(require(perm.TEMPLATES_MANAGE)), db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    name = _handle(service.delete_service, db, tenant, service_id)
    _changed(db, tenant)
    audit.record(db, p.tenant_id, "service_removed", f"{p.email} removed the service {name[:80]}",
                 actor_type="user", actor_id=p.email)
    return {"ok": True}


@router.post("/suggest")
def suggest(p: Principal = Depends(require(perm.TEMPLATES_MANAGE)), db: Session = Depends(get_db)):
    """Ask the AI again for every interval no person and no services file set. It gets service names and categories."""
    tenant = get_tenant(db, p.tenant_id)
    out = service.ask_ai_again(db, tenant)
    _changed(db, tenant)
    return out


@router.get("/template.csv")
def template(p: Principal = Depends(require(perm.PATIENTS_VIEW))):
    from app.modules.nurture import SERVICES_TEMPLATE

    return Response(SERVICES_TEMPLATE, media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="services-template.csv"'})


@router.post("/import")
async def import_services(file: UploadFile = File(...), p: Principal = Depends(require(perm.DATA_IMPORT)),
                          db: Session = Depends(get_db)):
    """A services file: our template, a price list, or a visits export (its services are read, never its clients)."""
    from app.orchestration import (
        import_services_file,  # it wires several modules; imported here to avoid a cycle
    )

    data = await file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, "File is larger than 5 MB")
    if not data.strip():
        raise HTTPException(400, "The file is empty")
    tenant = get_tenant(db, p.tenant_id)
    name, started = file.filename or "", time.monotonic()
    try:
        with db.begin_nested():  # a file that fails half way leaves nothing behind, but its log row is kept
            out = import_services_file(db, tenant, data, name)
    except ValueError as exc:
        imports.record(db, p.tenant_id, "services", page="services", filename=name, file_bytes=len(data), status="failed",
                       error=str(exc), duration_ms=int((time.monotonic() - started) * 1000), created_by=p.email)
        db.commit()
        raise HTTPException(400, str(exc)) from None
    stats = {k: out[k] for k in ("services", "new_services", "updated_services", "kept_services", "ai_intervals")}
    log = imports.record(db, p.tenant_id, "services", page="services", filename=name, file_bytes=len(data), sheet=out["sheet"],
                         headers=out["headers"], mapping=out["mapping"], mapping_source="rules", rows_read=out["rows"],
                         stats={**stats, "read_from": out["kind"]}, skipped=out["problems"],
                         duration_ms=int((time.monotonic() - started) * 1000), created_by=p.email)
    audit.record(db, p.tenant_id, "services_imported",
                 f"Services file ({name[:80]}): {out['new_services']} new, {out['updated_services']} updated",
                 status="sent", actor_type="user", actor_id=p.email, meta=stats)
    return {**stats, "kind": out["kind"], "sheet": out["sheet"], "problems": out["problems"], "log_id": str(log.id)}
