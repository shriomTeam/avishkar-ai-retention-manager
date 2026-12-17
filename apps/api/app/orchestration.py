"""Cross-module workflows used by Cloud Run Jobs and by the worker. Modules stay independent; this wires them."""

import logging
import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules import actions, nurture, reports, rules
from app.modules.connectors import Connection, active_connections, begin_sync
from app.modules.sync import sync_connection
from app.modules.tenancy import Tenant, list_tenants

log = logging.getLogger(__name__)


def run_sync_job(connection_id: uuid.UUID | None = None) -> dict:
    """Sync one connection, or all active ones. Each connection has its own transaction."""
    with SessionLocal() as db:
        ids = [connection_id] if connection_id else [c.id for c in active_connections(db)]
    totals = {"connections": 0, "failed": 0}
    for cid in ids:
        with SessionLocal() as db:  # first transaction: show "running" in the UI at once
            conn = db.get(Connection, cid)
            if conn is None or not begin_sync(conn):
                log.info("connection %s skipped: missing or already syncing", cid)
                continue
            db.commit()
        with SessionLocal() as db:
            conn = db.get(Connection, cid)
            stats = sync_connection(db, conn)
            reports.attribute_outcomes(db, conn.tenant_id)
            db.commit()
            totals["connections"] += 1
            totals["failed"] += 1 if conn.status == "error" else 0
            log.info("synced connection %s: %s", cid, stats)
    return totals


def run_rules_job(tenant_id: uuid.UUID | None = None) -> int:
    """Score patients and create actions for each tenant, then ask the AI worker for drafts."""
    with SessionLocal() as db:
        tenants = [db.get(Tenant, tenant_id)] if tenant_id else list_tenants(db)
        tenant_ids = [t.id for t in tenants if t]
    total = 0
    for tid in tenant_ids:
        with SessionLocal() as db:
            tenant = db.scalar(select(Tenant).where(Tenant.id == tid))
            new_ids = rules.run_rules(db, tenant)
            new_ids += nurture.run_nurture(db, tenant)  # treatment-cycle steps: thank-you, due reminder, follow-up, call
            db.commit()
        actions.request_analysis(new_ids)  # after commit, so the worker can see the rows
        total += len(new_ids)
    return total
