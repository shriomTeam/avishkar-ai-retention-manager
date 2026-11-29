import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decrypt_secret, encrypt_secret
from app.modules.connectors.base import PmsConnector
from app.modules.connectors.models import Connection
from app.modules.connectors.zenoti import ZenotiConnector

# Order and labels follow the design. Only Zenoti is built in the MVP.
PMS_CATALOG = [
    ("boulevard", "Boulevard", "BV", False), ("mangomint", "Mangomint", "MM", False),
    ("zenoti", "Zenoti", "ZN", True), ("jane", "Jane App", "JN", False),
    ("patientnow", "PatientNow", "PN", False), ("nextech", "Nextech", "NX", False),
    ("aesthetic_record", "Aesthetic Record", "AR", False),
]


def build_connector(conn: Connection) -> PmsConnector:
    if conn.provider == "zenoti":
        s = get_settings()
        return ZenotiConnector(decrypt_secret(conn.api_key_enc), s.zenoti_base_url, s.zenoti_calls_per_minute)
    raise ValueError(f"provider {conn.provider} is not supported")


def list_connections(db: Session, tenant_id: uuid.UUID) -> list[Connection]:
    return list(db.scalars(select(Connection).where(Connection.tenant_id == tenant_id)))


def active_connections(db: Session, tenant_id: uuid.UUID | None = None) -> list[Connection]:
    stmt = select(Connection).where(Connection.status != "disconnected")
    if tenant_id:
        stmt = stmt.where(Connection.tenant_id == tenant_id)
    return list(db.scalars(stmt))


def get_connection(db: Session, tenant_id: uuid.UUID, connection_id: uuid.UUID) -> Connection | None:
    c = db.get(Connection, connection_id)
    return c if c and c.tenant_id == tenant_id else None


def connect_zenoti(db: Session, tenant_id: uuid.UUID, api_key: str, center_id: str) -> Connection:
    """Check the key against Zenoti, then store it encrypted."""
    probe = ZenotiConnector(api_key, get_settings().zenoti_base_url, get_settings().zenoti_calls_per_minute)
    try:
        centers = probe.list_centers()
    finally:
        probe.close()
    match = next((c for c in centers if c.external_id == center_id), None)
    if match is None:
        raise ValueError("Center ID was not found for this API key")
    conn = db.scalar(select(Connection).where(Connection.tenant_id == tenant_id, Connection.provider == "zenoti"))
    if conn is None:
        conn = Connection(tenant_id=tenant_id, provider="zenoti")
        db.add(conn)
    conn.api_key_enc = encrypt_secret(api_key)
    conn.center_id, conn.center_name = center_id, match.name
    conn.status, conn.last_error = "active", None
    db.flush()
    return conn


def disconnect(db: Session, conn: Connection) -> None:
    conn.status = "disconnected"
    conn.api_key_enc = encrypt_secret("")  # drop the stored key


STALE_SYNC_HOURS = 2  # a sync that started longer ago is treated as dead (the job was killed)


def is_syncing(conn: Connection, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return conn.sync_started_at is not None and now - conn.sync_started_at < timedelta(hours=STALE_SYNC_HOURS)


def begin_sync(conn: Connection) -> bool:
    """Mark a sync as started. Returns False when one is already running."""
    if is_syncing(conn):
        return False
    conn.sync_started_at = datetime.now(timezone.utc)
    return True


def mark_synced(conn: Connection, error: str | None = None, stats: dict | None = None) -> None:
    conn.sync_started_at = None
    if error:
        conn.status, conn.last_error = "error", error[:500]
    else:
        conn.status, conn.last_error = "active", None
        conn.last_synced_at = datetime.now(timezone.utc)
        conn.last_stats = stats or {}


def sync_state(conn: Connection) -> dict:
    """What the Connections page shows about syncing."""
    if is_syncing(conn):
        state = "running"
    elif conn.status == "error":
        state = "error"
    elif conn.last_synced_at is None:
        state = "never"
    else:
        state = "ok"
    return {
        "state": state,
        "started_at": conn.sync_started_at.isoformat() if conn.sync_started_at else None,
        "last_synced_at": conn.last_synced_at.isoformat() if conn.last_synced_at else None,
        "error": conn.last_error if state == "error" else None,
        "stats": conn.last_stats or {},
    }
