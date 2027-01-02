import time
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import permissions as perm
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import Principal, current_principal, require
from app.modules import actions, audit, imports, outreach, patients, reports, sync, templates, whatsapp_send
from app.modules import whatsapp_connect as whatsapp
from app.modules.connectors import service
from app.modules.connectors.http import ConnectorError
from app.modules.connectors.registry import PROVIDERS, get_provider
from app.modules.tenancy import get_tenant

router = APIRouter(prefix="/connections", tags=["connections"])

MAX_CSV_BYTES = 20 * 1024 * 1024


class ZenotiConnect(BaseModel):
    api_key: str = Field(min_length=8, max_length=200)
    center_id: str = Field(min_length=8, max_length=64)


class ZenotiCenters(BaseModel):
    api_key: str = Field(min_length=8, max_length=200)


class WebhookSettings(BaseModel):
    signing_secret: str | None = Field(default=None, max_length=500)
    signature_header: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9-]*$")


def _pms_card(spec, c) -> dict:
    connected = bool(c and c.status != "disconnected")
    if connected:
        label = "Connected · syncing" if c.status == "active" else f"Sync error · {c.last_error or ''}"
    elif spec.key == "csv":
        label = "Available · upload any time"
    else:
        label = "Not connected" if spec.supported else "Coming soon"
    return {
        "key": spec.key, "name": spec.name, "logo": spec.logo, "built_pipes": list(spec.built_pipes),
        "csv_entities": list(spec.entities) if spec.csv else [],
        "connected": connected, "supported": spec.supported, "status_label": label,
        "connection_id": str(c.id) if connected else None,
        "last_synced_at": c.last_synced_at.isoformat() if connected and c.last_synced_at else None,
        "healthy": (connected and c.status == "active") or spec.key == "csv",
        "sync": service.sync_state(c) if connected else None,
        "webhook_url": service.webhook_url(c) if connected and spec.webhook else None,
        "webhook_signed": bool(connected and c.webhook_secret_enc),
    }


@router.get("")
def overview(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    mine = {c.provider: c for c in service.list_connections(db, p.tenant_id)}
    pms = [_pms_card(spec, mine.get(spec.key)) for spec in service.PMS_ORDER]
    if not p.can(perm.CONNECTIONS_MANAGE):  # webhook URLs are secrets
        for card in pms:
            card["webhook_url"] = None

    sms_ok, sms_label = outreach.sms_summary(tenant)
    wa_ok, wa_label = outreach.whatsapp_summary(db, tenant, templates.whatsapp_counts(db, tenant)["ready"])
    wa_setup = whatsapp_send.setup(db, tenant)
    email_ok, email_label = outreach.email_summary(tenant)
    channels = [
        {"key": "sms", "name": "SMS (Twilio)", "logo": "SMS", "healthy": sms_ok, "status_label": sms_label},
        {"key": "email", "name": "Email (SendGrid)", "logo": "EML", "healthy": email_ok, "status_label": email_label},
        # `state` is about the clinic's own Meta connection. `setup` says which window to open.
        {**whatsapp.card(db, p.tenant_id), "setup": wa_setup, "status_label": wa_label, "connected": bool(tenant.whatsapp_from_number),
         **({"healthy": wa_ok, "reconnect_by": None} if wa_setup == "number" else {})},
        {"key": "call", "name": "Phone call tasks", "logo": "CAL", "healthy": True,
         "status_label": "Enabled · routes to front desk"},
    ]
    baa = tenant.hipaa_baa_signed_at
    compliance = [
        {"key": "hipaa", "name": "HIPAA BAA signed", "healthy": baa is not None,
         "status_label": f"Active · signed {baa:%d %b %Y}" if baa else "Not recorded"},
        {"key": "tcpa", "name": "TCPA consent tracking", "healthy": True,
         "status_label": f"{patients.count_opted_in_sms(db, p.tenant_id):,} patients opted in"},
    ]
    if get_settings().region == "eu":  # no HIPAA or TCPA there
        compliance = [
            {"key": "dpa", "name": "Data processing agreement", "healthy": False, "status_label": "Ask your Avishkar contact"},
            {"key": "gdpr", "name": "GDPR consent tracking", "healthy": True, "status_label": compliance[1]["status_label"]},
        ]
    return {"pms": pms, "channels": channels, "compliance": compliance}


# ---------- Zenoti ----------

@router.post("/zenoti/centers")
def zenoti_centers(body: ZenotiCenters, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE))):
    """Check a key and list its centers, so the owner can pick one."""
    try:
        return {"centers": service.list_zenoti_centers(body.api_key.strip())}
    except ConnectorError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/zenoti", status_code=201)
def connect_zenoti(body: ZenotiConnect, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    try:
        conn = service.connect_zenoti(db, p.tenant_id, body.api_key.strip(), body.center_id.strip())
    except (ConnectorError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from None
    audit.record(db, p.tenant_id, "connection_added", f"Zenoti connected ({conn.center_name})",
                 status="sent", actor_type="user", actor_id=p.email)
    return {"id": str(conn.id), "webhook_url": service.webhook_url(conn)}


# ---------- webhook pipe settings ----------

def _owned(db: Session, p: Principal, connection_id: uuid.UUID):
    conn = service.get_connection(db, p.tenant_id, connection_id)
    if conn is None or conn.status == "disconnected":
        raise HTTPException(404)
    return conn


@router.post("/{connection_id}/webhook/rotate")
def rotate_webhook(connection_id: uuid.UUID, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    conn = _owned(db, p, connection_id)
    if get_provider(conn.provider).webhook is None:
        raise HTTPException(400, "This platform has no webhook pipe")
    service.rotate_webhook_token(conn)
    audit.record(db, p.tenant_id, "webhook_rotated", f"{conn.provider} webhook URL changed",
                 actor_type="user", actor_id=p.email)
    return {"webhook_url": service.webhook_url(conn)}


@router.put("/{connection_id}/webhook")
def webhook_settings(connection_id: uuid.UUID, body: WebhookSettings, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)),
                     db: Session = Depends(get_db)):
    conn = _owned(db, p, connection_id)
    service.set_webhook_secret(conn, (body.signing_secret or "").strip() or None,
                               (body.signature_header or "").strip() or None)
    return {"webhook_signed": bool(conn.webhook_secret_enc)}


@router.get("/{connection_id}/events")
def recent_events(connection_id: uuid.UUID, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    """Last webhook deliveries and CSV imports, for troubleshooting (no payloads)."""
    conn = _owned(db, p, connection_id)
    rows = db.scalars(select(sync.IngestEvent).where(sync.IngestEvent.connection_id == conn.id)
                      .order_by(sync.IngestEvent.received_at.desc()).limit(50))
    return [{"pipe": r.pipe, "event_type": r.event_type, "status": r.status, "error": r.error, "stats": r.stats,
             "received_at": r.received_at.isoformat()} for r in rows]


@router.post("/{connection_id}/webhook/replay")
def replay_webhooks(connection_id: uuid.UUID, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    conn = _owned(db, p, connection_id)
    replayed = sync.replay_failed_webhooks(db, conn)
    reports.attribute_outcomes(db, conn.tenant_id)
    return {"replayed": replayed}


# ---------- CSV pipe ----------

@router.post("/csv/{provider}")
async def upload_csv(provider: str, entity: str = Form("auto"), file: UploadFile = File(...), consent: bool = Form(False),
                     page: str = Form("connections"), p: Principal = Depends(require(perm.DATA_IMPORT)),
                     db: Session = Depends(get_db)):
    """Import an export file: the one upload for Settings, Dormant patients and Nurture. `provider` = the platform the
    file came from (or `csv` for any other file). `consent`: the owner confirmed the clients agreed to messages."""
    from app.orchestration import (
        import_client_file,  # it wires several modules; imported here to avoid a cycle
    )

    if provider not in PROVIDERS:
        raise HTTPException(404, "Unknown platform")
    data = await file.read(MAX_CSV_BYTES + 1)
    if len(data) > MAX_CSV_BYTES:
        raise HTTPException(413, "File is larger than 20 MB; split it")
    if not data.strip():
        raise HTTPException(400, "The file is empty")
    tenant = get_tenant(db, p.tenant_id)
    conn = service.get_connection_by_provider(db, p.tenant_id, provider)
    name, started = file.filename or "", time.monotonic()
    # a client list sent from Settings > Data import comes here too: its columns are found by their names
    log = {"page": page if page in ("connections", "data_import") else "connections", "filename": name, "file_bytes": len(data), "consent_confirmed": consent, "created_by": p.email,
           "mapping_source": "preset" if provider != "csv" else "rules"}
    kind = "platform" if provider != "csv" else "clients"
    try:
        with db.begin_nested():  # a file that fails half way leaves nothing behind, but its log row is kept
            result = import_client_file(db, tenant, provider, entity, data, filename=name, consent=consent,
                                        user_email=p.email, connection_id=conn.id if conn else None)
    except ValueError as exc:
        imports.record(db, p.tenant_id, kind, status="failed", error=str(exc),
                       duration_ms=int((time.monotonic() - started) * 1000), **log)
        db.commit()
        raise HTTPException(400, str(exc)) from None
    stats = {**result.get("stats", {}), **{f"nurture_{k}": v for k, v in (result.get("nurture") or {}).items()},
             **{k: v for k, v in (result.get("segments") or {}).items() if k in ("dormant", "at_risk")},
             "today": result.get("today", 0), "provider": provider, "entity": entity}
    imports.record(db, p.tenant_id, kind, rows_read=sum(v for k, v in result.get("stats", {}).items() if isinstance(v, int) and k != "skipped"),
                   stats=stats, skipped=result.get("skipped") or [], ai_asked=bool(result.get("ai_helped")),
                   duration_ms=int((time.monotonic() - started) * 1000), **log)
    new_ids = result.pop("new_action_ids", [])
    db.commit()  # the drafts for Today are written after the commit, so the worker sees the rows
    actions.request_analysis(new_ids)
    return result


@router.delete("/{connection_id}")
def disconnect(connection_id: uuid.UUID, p: Principal = Depends(require(perm.CONNECTIONS_MANAGE)), db: Session = Depends(get_db)):
    conn = service.get_connection(db, p.tenant_id, connection_id)
    if conn is None:
        raise HTTPException(404)
    service.disconnect(db, conn)
    audit.record(db, p.tenant_id, "connection_removed", f"{conn.provider} disconnected",
                 actor_type="user", actor_id=p.email)
    return {"ok": True}
