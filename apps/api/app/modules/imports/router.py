"""Settings > Data import: read a client file, let staff confirm which column is which, import it, and keep a log.

Two steps, so nothing is saved before staff have seen the matching:
1. POST /imports/preview reads the file and proposes a mapping (the one used last time for the same columns, else our
   rules, else the AI's, which gets the column names only). The first rows are shown to staff, never to the AI.
2. POST /imports saves it with the mapping staff confirmed. Service, visit date, a way to reach the client and a
   consent column are required; a file without consent column needs staff to say so.
"""

import json
import time
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.db import get_db
from app.core.security import Principal, require
from app.modules import actions, nurture
from app.modules.imports import service
from app.modules.tenancy import get_tenant

router = APIRouter(prefix="/imports", tags=["imports"])

MAX_FILE_BYTES = 20 * 1024 * 1024
MAPPING_SOURCES = ("rules", "saved", "ai")


async def _read(file: UploadFile) -> bytes:
    data = await file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, "File is larger than 20 MB; split it")
    if not data.strip():
        raise HTTPException(400, "The file is empty")
    return data


@router.get("")
def logs(kind: str | None = None, p: Principal = Depends(require(perm.DATA_IMPORT)), db: Session = Depends(get_db)):
    return {"imports": service.list_logs(db, p.tenant_id, kind)}


@router.get("/{log_id}")
def log_detail(log_id: uuid.UUID, p: Principal = Depends(require(perm.DATA_IMPORT)), db: Session = Depends(get_db)):
    try:
        return service.get_log(db, p.tenant_id, log_id)
    except LookupError:
        raise HTTPException(404, "Not found") from None


@router.post("/preview")
async def preview(file: UploadFile = File(...), sheet: str | None = Form(None), p: Principal = Depends(require(perm.DATA_IMPORT)),
                  db: Session = Depends(get_db)):
    """What is in the file and the proposed mapping. Nothing is saved."""
    data = await _read(file)
    try:
        out = nurture.preview_file(db, get_tenant(db, p.tenant_id), data, file.filename or "", sheet or None)
    except nurture.NurtureError as exc:
        raise HTTPException(400, str(exc)) from None
    return {**out, "missing_for_import": nurture.missing_for_import(out["mapping"], no_consent_column=False)}


@router.post("")
async def run_import(file: UploadFile = File(...), mapping: str = Form(...), sheet: str | None = Form(None),
                     consent: bool = Form(False), no_consent_column: bool = Form(False), mapping_source: str = Form("rules"),
                     edited: bool = Form(False), ai_asked: bool = Form(False), ai_columns: str = Form("[]"),
                     p: Principal = Depends(require(perm.DATA_IMPORT)), db: Session = Depends(get_db)):
    """Import the file with the confirmed mapping. `consent`: staff confirmed the clients agreed to texts and emails.
    `no_consent_column`: staff confirmed the file has no consent column. The other fields are for the log."""
    from app.orchestration import (
        import_mapped_file,  # it wires several modules; imported here to avoid a cycle
    )

    data = await _read(file)
    try:
        chosen = json.loads(mapping)
        columns = json.loads(ai_columns)
    except ValueError:
        raise HTTPException(400, "The column choices could not be read") from None
    if not isinstance(chosen, dict) or not isinstance(columns, list):
        raise HTTPException(400, "The column choices could not be read")
    chosen = {str(k): (str(v) if v else None) for k, v in chosen.items()}
    tenant, name, started = get_tenant(db, p.tenant_id), file.filename or "", time.monotonic()
    source = "staff" if edited else (mapping_source if mapping_source in MAPPING_SOURCES else "rules")
    # Only what the preview sent to the AI is logged: header names and a kind. Anything else in the field is dropped.
    columns = [{"header": str(c.get("header", ""))[:200], "looks_like": str(c.get("looks_like", ""))[:16]}
               for c in columns if isinstance(c, dict)][:200] if ai_asked else []
    log = {"page": "data_import", "filename": name, "file_bytes": len(data), "sheet": sheet or "", "mapping": chosen,
           "mapping_source": source, "ai_asked": ai_asked, "ai_columns": columns, "consent_confirmed": consent,
           "no_consent_column": no_consent_column, "created_by": p.email}

    def failed(message: str):
        service.record(db, p.tenant_id, "clients", status="failed", error=message,
                       duration_ms=int((time.monotonic() - started) * 1000), **log)
        db.commit()
        raise HTTPException(400, message)

    missing = nurture.missing_for_import(chosen, no_consent_column)
    if missing:
        failed("Choose a column for: " + ", ".join(missing))
    try:
        with db.begin_nested():  # a file that fails half way leaves nothing behind, but its log row is kept
            result = import_mapped_file(db, tenant, data, name, sheet=sheet or None, mapping=chosen, consent=consent,
                                        user_email=p.email)
    except (ValueError, nurture.NurtureError) as exc:
        failed(str(exc))
    details, table = result.pop("details"), result.pop("table")
    log.update(sheet=table["sheet"], header_row=table["header_row"], headers=table["headers"])
    stats = {**details, "drafts": result["nurture"].get("drafts", 0), "today": result.get("today", 0),
             **{k: v for k, v in (result.get("segments") or {}).items() if k in ("dormant", "at_risk")}}
    row = service.record(db, p.tenant_id, "clients", rows_read=details["rows"], stats=stats, skipped=result["skipped"],
                         duration_ms=int((time.monotonic() - started) * 1000), **log)
    new_ids = result.pop("new_action_ids", [])
    db.commit()  # the drafts for Today are written after the commit, so the worker sees the rows
    actions.request_analysis(new_ids)
    return {**result, "details": stats, "log_id": str(row.id)}
