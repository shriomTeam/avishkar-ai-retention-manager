import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import Principal, current_principal, require_owner
from app.modules import audit, outreach, patients
from app.modules.connectors import service
from app.modules.connectors.zenoti import ZenotiError
from app.modules.tenancy import get_tenant

router = APIRouter(prefix="/connections", tags=["connections"])


class ZenotiConnect(BaseModel):
    api_key: str = Field(min_length=8, max_length=200)
    center_id: str = Field(min_length=8, max_length=64)


@router.get("")
def overview(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    tenant = get_tenant(db, p.tenant_id)
    mine = {c.provider: c for c in service.list_connections(db, p.tenant_id)}

    pms = []
    for key, name, logo, supported in service.PMS_CATALOG:
        c = mine.get(key)
        connected = bool(c and c.status != "disconnected")
        if connected:
            label = "Connected · syncing" if c.status == "active" else f"Sync error · {c.last_error or ''}"
        else:
            label = "Not connected" if supported else "Not connected · coming soon"
        pms.append({"key": key, "name": name, "logo": logo, "connected": connected, "supported": supported,
                    "status_label": label, "connection_id": str(c.id) if connected else None,
                    "last_synced_at": c.last_synced_at.isoformat() if connected and c.last_synced_at else None,
                    "healthy": connected and c.status == "active",
                    "sync": service.sync_state(c) if connected else None})
    pms.append({"key": "csv", "name": "CSV upload", "logo": "CSV", "connected": False, "supported": False,
                "status_label": "Available · no sync", "connection_id": None, "healthy": True, "last_synced_at": None,
                "sync": None})

    sms_ok, sms_label = outreach.sms_summary(tenant)
    email_ok, email_label = outreach.email_summary(tenant)
    channels = [
        {"key": "sms", "name": "SMS (Twilio)", "logo": "SMS", "healthy": sms_ok, "status_label": sms_label},
        {"key": "email", "name": "Email (SendGrid)", "logo": "EML", "healthy": email_ok, "status_label": email_label},
        # WhatsApp and phone call tasks are placeholders for now.
        {"key": "whatsapp", "name": "WhatsApp Business", "logo": "WA", "healthy": False,
         "status_label": "Not connected · coming soon"},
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
    return {"pms": pms, "channels": channels, "compliance": compliance}


@router.post("/zenoti", status_code=201)
def connect_zenoti(body: ZenotiConnect, p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    try:
        conn = service.connect_zenoti(db, p.tenant_id, body.api_key.strip(), body.center_id.strip())
    except ZenotiError as exc:
        raise HTTPException(400, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    audit.record(db, p.tenant_id, "connection_added", f"Zenoti connected ({conn.center_name})",
                 status="sent", actor_type="user", actor_id=p.email)
    return {"id": str(conn.id)}


@router.delete("/{connection_id}")
def disconnect(connection_id: uuid.UUID, p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    conn = service.get_connection(db, p.tenant_id, connection_id)
    if conn is None:
        raise HTTPException(404)
    service.disconnect(db, conn)
    audit.record(db, p.tenant_id, "connection_removed", f"{conn.provider} disconnected",
                 actor_type="user", actor_id=p.email)
    return {"ok": True}
