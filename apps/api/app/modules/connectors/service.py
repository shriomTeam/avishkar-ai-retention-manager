import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decrypt_secret, encrypt_secret
from app.modules.connectors.base import ApiPoller, CsvIngestor, WebhookReceiver
from app.modules.connectors.models import Connection
from app.modules.connectors.registry import PROVIDERS, get_provider

# Order of the Connections page: tier 1 first, plain CSV last.
PMS_ORDER = sorted(PROVIDERS.values(), key=lambda p: (p.tier == 0, p.tier, not p.supported, p.name))


# ---------- credentials and pipe factories ----------

def get_credentials(conn: Connection) -> dict:
    raw = decrypt_secret(conn.api_key_enc) if conn.api_key_enc else ""
    if raw.startswith("{"):
        try:
            return json.loads(raw)
        except ValueError:
            pass
    return {"api_key": raw}


def _poller_config(conn: Connection) -> dict:
    s = get_settings()
    base = {"zenoti": {"base_url": s.zenoti_base_url, "calls_per_minute": s.zenoti_calls_per_minute}}
    return {**base.get(conn.provider, {}), **(conn.config or {})}


def build_poller(conn: Connection) -> ApiPoller:
    spec = get_provider(conn.provider)
    if spec.poller is None:
        raise ValueError(f"{spec.name} has no API pipe yet")
    return spec.poller(get_credentials(conn), _poller_config(conn))


build_connector = build_poller  # older name


def build_webhook_receiver(conn: Connection) -> WebhookReceiver:
    spec = get_provider(conn.provider)
    if spec.webhook is None:
        raise ValueError(f"{spec.name} has no webhook pipe yet")
    secret = decrypt_secret(conn.webhook_secret_enc) if conn.webhook_secret_enc else None
    return spec.webhook(secret, conn.config or {})


def build_csv_ingestor(provider: str, timezone_name: str) -> CsvIngestor:
    spec = get_provider(provider)
    if spec.csv is None:
        raise ValueError(f"{spec.name} has no CSV import yet")
    return spec.csv(timezone_name)


# ---------- connections ----------

def list_connections(db: Session, tenant_id: uuid.UUID) -> list[Connection]:
    return list(db.scalars(select(Connection).where(Connection.tenant_id == tenant_id)))


def active_connections(db: Session, tenant_id: uuid.UUID | None = None, *, pollable: bool = True) -> list[Connection]:
    """Connections the sync job should pull. Webhook-only or CSV-only platforms are left out."""
    stmt = select(Connection).where(Connection.status != "disconnected")
    if tenant_id:
        stmt = stmt.where(Connection.tenant_id == tenant_id)
    rows = list(db.scalars(stmt))
    if pollable:
        rows = [c for c in rows if c.provider in PROVIDERS and PROVIDERS[c.provider].poller is not None]
    return rows


def get_connection(db: Session, tenant_id: uuid.UUID, connection_id: uuid.UUID) -> Connection | None:
    c = db.get(Connection, connection_id)
    return c if c and c.tenant_id == tenant_id else None


def get_connection_by_provider(db: Session, tenant_id: uuid.UUID, provider: str) -> Connection | None:
    return db.scalar(select(Connection).where(Connection.tenant_id == tenant_id, Connection.provider == provider))


def _save(db: Session, tenant_id: uuid.UUID, provider: str, credentials: dict | str, center_id: str,
          center_name: str) -> Connection:
    conn = get_connection_by_provider(db, tenant_id, provider)
    if conn is None:
        conn = Connection(tenant_id=tenant_id, provider=provider, config={})
        db.add(conn)
    conn.api_key_enc = encrypt_secret(credentials if isinstance(credentials, str) else json.dumps(credentials))
    conn.center_id, conn.center_name = center_id, center_name
    conn.status, conn.last_error = "active", None
    if not conn.webhook_token and get_provider(provider).webhook is not None:
        conn.webhook_token = new_webhook_token()
    db.flush()
    return conn


def connect_zenoti(db: Session, tenant_id: uuid.UUID, api_key: str, center_id: str) -> Connection:
    """Check the key against Zenoti, then store it encrypted."""
    s = get_settings()
    probe = get_provider("zenoti").poller({"api_key": api_key},
                                          {"base_url": s.zenoti_base_url, "calls_per_minute": s.zenoti_calls_per_minute})
    try:
        centers = probe.list_centers()
    finally:
        probe.close()
    match = next((c for c in centers if c.external_id == center_id), None)
    if match is None:
        raise ValueError("Center ID was not found for this API key")
    return _save(db, tenant_id, "zenoti", api_key, center_id, match.name)


def list_zenoti_centers(api_key: str) -> list[dict]:
    """Lets the owner pick a center after pasting the key, instead of finding the GUID by hand."""
    s = get_settings()
    probe = get_provider("zenoti").poller({"api_key": api_key},
                                          {"base_url": s.zenoti_base_url, "calls_per_minute": s.zenoti_calls_per_minute})
    try:
        return [{"id": c.external_id, "name": c.name, "timezone": c.timezone} for c in probe.list_centers()]
    finally:
        probe.close()


def disconnect(db: Session, conn: Connection) -> None:
    conn.status = "disconnected"
    conn.api_key_enc = encrypt_secret("")  # drop the stored key
    conn.webhook_token = None  # the old URL stops working
    conn.webhook_secret_enc = None


# ---------- webhook pipe ----------

def new_webhook_token() -> str:
    return secrets.token_urlsafe(32)


def find_by_webhook_token(db: Session, token: str) -> Connection | None:
    if not token or len(token) < 32:
        return None
    conn = db.scalar(select(Connection).where(Connection.webhook_token == token))
    return conn if conn and conn.status != "disconnected" else None


def rotate_webhook_token(conn: Connection) -> str:
    conn.webhook_token = new_webhook_token()
    return conn.webhook_token


def set_webhook_secret(conn: Connection, secret: str | None, signature_header: str | None) -> None:
    conn.webhook_secret_enc = encrypt_secret(secret) if secret else None
    cfg = dict(conn.config or {})
    if signature_header:
        cfg["webhook_signature_header"] = signature_header
    else:
        cfg.pop("webhook_signature_header", None)
    conn.config = cfg


def webhook_url(conn: Connection) -> str | None:
    if not conn.webhook_token:
        return None
    return f"{get_settings().public_base_url.rstrip('/')}/webhooks/pms/{conn.webhook_token}"


def mark_webhook_received(conn: Connection) -> None:
    conn.last_webhook_at = datetime.now(timezone.utc)


# ---------- sync state ----------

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
        "last_webhook_at": conn.last_webhook_at.isoformat() if conn.last_webhook_at else None,
    }
