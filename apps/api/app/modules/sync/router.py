import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.config import get_settings
from app.core.db import get_db
from app.core.jobs import run_job
from app.core.security import Principal, require
from app.modules import audit
from app.modules.connectors import Connection, get_provider, is_syncing

router = APIRouter(prefix="/sync", tags=["sync"])


@router.post("/{connection_id}", status_code=202)
def sync_now(connection_id: uuid.UUID, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    """Manual sync button. A Cloud Run Job does the work, because syncs can run for many minutes."""
    conn = db.get(Connection, connection_id)
    if conn is None or conn.tenant_id != p.tenant_id:
        raise HTTPException(404)
    if get_provider(conn.provider).poller is None:
        raise HTTPException(400, "This platform has no API sync; it sends data by webhook or CSV")
    if is_syncing(conn):
        raise HTTPException(409, "A sync is already running")
    audit.record(db, p.tenant_id, "sync_requested", "Manual sync requested", actor_type="user", actor_id=p.email)
    run_job(get_settings().job_sync_name, "/internal/sync", {"CONNECTION_ID": str(conn.id)})
    return {"queued": True}
