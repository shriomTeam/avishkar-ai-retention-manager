"""The import log: every file a clinic uploads, done or failed, with what was read and saved.

A failed import is rolled back, so its log row is written after the rollback, in its own commit: the clinic still
sees that the file was tried and why it failed."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.imports.models import ImportLog

MAX_SKIPPED = 50
LIST_LIMIT = 100


def record(db: Session, tenant_id: uuid.UUID, kind: str, *, page: str = "", filename: str = "", file_bytes: int = 0,
           sheet: str = "", header_row: int | None = None, headers: list | None = None, mapping: dict | None = None,
           mapping_source: str = "", ai_asked: bool = False, ai_columns: list | None = None, consent_confirmed: bool = False,
           no_consent_column: bool = False, status: str = "done", error: str = "", rows_read: int = 0,
           stats: dict | None = None, skipped: list | None = None, duration_ms: int = 0, created_by: str = "") -> ImportLog:
    row = ImportLog(
        tenant_id=tenant_id, kind=kind, page=page[:32], filename=(filename or "")[:200], file_bytes=file_bytes,
        sheet=(sheet or "")[:200], header_row=header_row, headers=[str(h)[:200] for h in (headers or [])][:200],
        mapping={k: v for k, v in (mapping or {}).items() if v}, mapping_source=mapping_source[:16], ai_asked=ai_asked,
        ai_columns=list(ai_columns or [])[:200], consent_confirmed=consent_confirmed, no_consent_column=no_consent_column,
        status=status, error=(error or "")[:500], rows_read=rows_read, stats=stats or {},
        skipped=[str(s)[:200] for s in (skipped or [])][:MAX_SKIPPED], duration_ms=duration_ms, created_by=created_by[:320])
    db.add(row)
    db.flush()
    return row


def view(r: ImportLog, full: bool = False) -> dict:
    out = {"id": str(r.id), "kind": r.kind, "page": r.page, "filename": r.filename, "file_bytes": r.file_bytes,
           "sheet": r.sheet, "status": r.status, "error": r.error, "rows_read": r.rows_read, "stats": r.stats,
           "mapping_source": r.mapping_source, "ai_asked": r.ai_asked, "consent_confirmed": r.consent_confirmed,
           "no_consent_column": r.no_consent_column, "skipped_count": len(r.skipped or []), "duration_ms": r.duration_ms,
           "created_by": r.created_by, "created_at": r.created_at.isoformat() if r.created_at else None}
    if full:
        out.update({"header_row": r.header_row, "headers": r.headers, "mapping": r.mapping, "ai_columns": r.ai_columns,
                    "skipped": r.skipped})
    return out


def list_logs(db: Session, tenant_id: uuid.UUID, kind: str | None = None, limit: int = LIST_LIMIT) -> list[dict]:
    q = select(ImportLog).where(ImportLog.tenant_id == tenant_id)
    if kind:
        q = q.where(ImportLog.kind == kind)
    return [view(r) for r in db.scalars(q.order_by(ImportLog.created_at.desc()).limit(limit))]


def get_log(db: Session, tenant_id: uuid.UUID, log_id: uuid.UUID) -> dict:
    r = db.get(ImportLog, log_id)
    if r is None or r.tenant_id != tenant_id:
        raise LookupError("import not found")
    return view(r, full=True)
