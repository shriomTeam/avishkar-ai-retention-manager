"""Cross-module workflows used by Cloud Run Jobs and by the worker. Modules stay independent; this wires them."""

import logging
import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.events import emit, reported
from app.modules import actions, audit, clinic_services, nurture, reports, rules, templates
from app.modules.connectors import Connection, active_connections, begin_sync
from app.modules.sync import detect_csv, ingest_csv, sync_connection
from app.modules.tenancy import Tenant, list_tenants

log = logging.getLogger(__name__)


def _report_job(name: str, work, succeeded=lambda result: True):
    """Run a job and tell the monitor how it ended, so it can also notice a job that never ran."""
    try:
        result = work()
    except Exception as exc:
        emit("job_finished", job=name, ok=False, error=exc)
        reported(exc)
        raise
    ok = succeeded(result)
    emit("job_finished", severity="INFO" if ok else "ERROR", job=name, ok=ok)
    return result


def run_sync_job(connection_id: uuid.UUID | None = None) -> dict:
    """Sync one connection, or all active ones. Each connection has its own transaction."""
    if connection_id:  # "Sync now" for one clinic is not the nightly job
        return _sync(connection_id)
    return _report_job("sync", lambda: _sync(None), lambda totals: not totals["failed"])


def _sync(connection_id: uuid.UUID | None) -> dict:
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


def run_scrub_log_names_job() -> int:
    with SessionLocal() as db:
        changed = audit.scrub_names(db)
        db.commit()
    return changed


def run_attribution_job(apply: bool = False, tenant_id: uuid.UUID | None = None) -> list[dict]:
    """Recalculate the credited bookings of each clinic and say what changes. Saved only with `apply`."""
    with SessionLocal() as db:
        ids = [tenant_id] if tenant_id else [t.id for t in list_tenants(db)]
    out = []
    for tid in ids:
        with SessionLocal() as db:
            before = reports.totals(db, tid)
            reports.attribute_outcomes(db, tid)
            after = reports.totals(db, tid)
            if apply:
                db.commit()
            else:
                db.rollback()
        out.append({"tenant_id": str(tid), "before": before, "after": after, "saved": apply})
    return out


def run_rules_job(tenant_id: uuid.UUID | None = None) -> int:
    """Score patients and create actions for each tenant, then ask the AI worker for drafts."""
    if tenant_id:
        return _rules(tenant_id)
    return _report_job("rules", lambda: _rules(None))


def _rules(tenant_id: uuid.UUID | None) -> int:
    with SessionLocal() as db:
        tenants = [db.get(Tenant, tenant_id)] if tenant_id else list_tenants(db)
        tenant_ids = [t.id for t in tenants if t]
    total = 0
    for tid in tenant_ids:
        with SessionLocal() as db:
            tenant = db.scalar(select(Tenant).where(Tenant.id == tid))
            new_ids = rules.run_rules(db, tenant)
            new_ids += nurture.run_nurture(db, tenant)  # treatment-cycle steps: thank-you, due reminder, follow-up, call
            again = templates.reopen_waiting(db, tid)  # cards that found no approved template: there may be one now
            db.commit()
        actions.request_analysis(new_ids)  # after commit, so the worker can see the rows
        actions.request_analysis(again, again=True)
        total += len(new_ids)
    return total


def import_client_file(db, tenant: Tenant, provider: str, entity: str, data: bytes, *, filename: str = "",
                       consent: bool = False, user_email: str = "", connection_id: uuid.UUID | None = None) -> dict:
    """The one upload for every page (Settings, Dormant patients, Nurture). The file's clients and visits are saved
    once, then every page is brought up to date: patients are labelled (dormant, at risk) and Nurture learns the
    services and rebuilds each client's cycle. Then the rules and Nurture run as the morning job does, so Today lists
    the dormant patients and Nurture has today's steps at once: as drafts to approve, nothing is sent. `new_action_ids` is for the caller, to queue the drafts
    after its commit.

    Known column names are read first (French and English, platform presets). When they find no visit date in an
    "any other file" upload, Nurture's column matching (the AI's when it is on) gets a look before anything is saved:
    a visits file from other software must not be saved as a bare client list."""
    matched = _visits_by_matching(db, tenant, provider, entity, data, filename)
    if matched is None:
        result = ingest_csv(db, tenant.id, provider, entity, data, timezone_name=tenant.timezone,
                            connection_id=connection_id, filename=filename, assume_consent=consent)
        result["read_by"] = "columns"
        result["nurture"] = nurture.sync_from_visits(db, tenant, filename=filename, stats=result["stats"],
                                                     consent=consent, user_email=user_email)
    else:
        out = nurture.import_file(db, tenant, data, filename, sheet=matched["sheet"], mapping=matched["mapping"],
                                  consent=consent, user_email=user_email)
        s = out["stats"]
        result = {"stats": {"clients": s["clients"], "appointments": s["visits"], "skipped": s["skipped"]},
                  "skipped": out["skipped"], "read_by": "matching", "ai_helped": matched["mapping_source"] == "ai",
                  "nurture": {"services": s["services"], "new_services": s["new_services"], "journeys": s["journeys"]}}
    return _after_import(db, tenant, result)


def _after_import(db, tenant: Tenant, result: dict) -> dict:
    """Bring every page up to date after a client file, as the morning job does. Nothing is sent: drafts to approve."""
    reports.attribute_outcomes(db, tenant.id)  # a clinic that only uploads files has no nightly sync to do it
    result["new_action_ids"] = rules.run_rules(db, tenant)  # labels everyone and fills the empty places on Today
    steps = nurture.run_nurture(db, tenant)  # today's Nurture steps too, as the morning job and "Find who" do
    result["new_action_ids"] += steps
    result["nurture"] = {**(result.get("nurture") or {}), "drafts": len(steps)}
    result["segments"] = rules.segment_counts(db, tenant)
    result["today"] = len(actions.open_today_cards(db, tenant.id))
    return result


def import_mapped_file(db, tenant: Tenant, data: bytes, filename: str, *, sheet: str | None, mapping: dict,
                       consent: bool = False, user_email: str = "") -> dict:
    """The Data import page: the file with the columns staff confirmed in the matching window. Saves its clients,
    visits and services, then brings every page up to date. `new_action_ids` is for the caller, after its commit."""
    out = nurture.import_file(db, tenant, data, filename, sheet=sheet, mapping=mapping, consent=consent,
                              user_email=user_email)
    s = out["stats"]
    result = {"stats": {"clients": s["clients"], "appointments": s["visits"], "skipped": s["skipped"]},
              "details": s, "table": out["table"], "skipped": out["skipped"], "read_by": "matching",
              "nurture": {"services": s["services"], "new_services": s["new_services"], "journeys": s["journeys"]}}
    return _after_import(db, tenant, result)


def import_services_file(db, tenant: Tenant, data: bytes, filename: str) -> dict:
    """The Services page upload: a price list, our template, or a visits export. Saves the services and brings the
    Nurture cycles in line with their intervals. Reads no client."""
    found = nurture.read_services_file(data, filename)
    saved = clinic_services.save_from_file(db, tenant, [dict(r) for r in found["rows"]])
    nurture.refresh_journeys(db, tenant)
    return {**saved, "kind": found["kind"], "sheet": found["sheet"], "headers": found["headers"],
            "mapping": found["mapping"], "rows": len(found["rows"])}


def services_changed(db, tenant: Tenant) -> None:
    """A service was added, changed or removed: each client's cycle follows its interval and reminder group."""
    nurture.refresh_journeys(db, tenant)


def _visits_by_matching(db, tenant: Tenant, provider: str, entity: str, data: bytes, filename: str) -> dict | None:
    """Nurture's reading of the file (sheet and column mapping) when the known column names miss its visits, else
    None. Only for "any other file": a platform export keeps its preset, so it merges with that platform's data."""
    if provider != "csv" or entity not in ("auto", "appointment"):
        return None
    try:
        if detect_csv(provider, data) != "client":
            return None  # visits or sales found by their column names
    except ValueError:
        pass  # no known column at all: maybe the matching can read it
    try:
        prev = nurture.preview_file(db, tenant, data, filename)
    except nurture.NurtureError:
        return None
    return None if prev["missing"] else prev
