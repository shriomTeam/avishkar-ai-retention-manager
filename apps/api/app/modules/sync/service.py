"""The three ingestion pipes, run against the database:

    sync_connection  - ApiPoller: scheduled / manual pull
    ingest_webhook   - WebhookReceiver: one pushed delivery
    ingest_csv       - CsvIngestor: one uploaded file

All three hand CanonicalEvents to the Normalizer.
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.events import emit
from app.modules import audit, patients
from app.modules.connectors import (
    CanonicalEvent,
    Connection,
    WebhookAuthError,
    build_csv_ingestor,
    build_poller,
    build_webhook_receiver,
    mark_synced,
    mark_webhook_received,
    read_csv,
)
from app.modules.sync.models import IngestEvent
from app.modules.sync.normalizer import Normalizer

log = logging.getLogger(__name__)

HISTORY_DAYS = 365   # first sync: how far back to read appointments and sales
FUTURE_DAYS = 60     # always: how far ahead to read booked appointments
OVERLAP_DAYS = 8     # later syncs re-read the last days to catch status changes
PACKAGE_CAP = 300    # package calls per run (Zenoti allows 60 calls a minute)


# ---------------------------------------------------------------------------
# Pipe 1: ApiPoller
# ---------------------------------------------------------------------------

def sync_connection(db: Session, conn: Connection, now: datetime | None = None) -> dict:
    """Pull one connection into the canonical tables. Safe to run again (upserts)."""
    now = now or datetime.now(timezone.utc)
    poller = build_poller(conn)
    stats: dict = {"guests": 0, "appointments": 0, "packages": 0}
    try:
        first = conn.last_synced_at is None
        since = None if first else conn.last_synced_at - timedelta(days=1)
        start = now - timedelta(days=HISTORY_DAYS if first else OVERLAP_DAYS)
        end = now + timedelta(days=FUTURE_DAYS)
        norm = Normalizer(db, conn.tenant_id, conn.provider, resolve_client=poller.get_guest)

        # The guest list has no consent flags, so read details for each guest that changed.
        for g in poller.iter_guests(conn.center_id, since):
            norm.apply_one(CanonicalEvent.upsert(poller.get_guest(g.external_id)))

        appt_guests: set[str] = set()
        for a in poller.iter_appointments(conn.center_id, start, end):
            norm.apply_one(CanonicalEvent.upsert(a))
            appt_guests.add(a.guest_external_id)

        for ext_id in list(appt_guests)[:PACKAGE_CAP]:
            for pk in poller.list_packages(ext_id, conn.center_id):
                pk.guest_external_id = pk.guest_external_id or ext_id
                norm.apply_one(CanonicalEvent.upsert(pk))

        # Optional data: a failure here is reported but does not fail the sync.
        warnings: list[str] = []
        optional = [
            ("sales", "iter_sales", lambda f: f(conn.center_id, start, now)),
            ("staff", "list_staff", lambda f: f(conn.center_id)),
            ("services", "list_services", lambda f: f(conn.center_id)),
            ("inventory", "list_inventory", lambda f: f(conn.center_id, now)),
        ]
        for name, method, call in optional:
            fn = getattr(poller, method, None)
            if fn is None:
                continue
            try:
                with db.begin_nested():
                    for dto in call(fn):
                        norm.apply_one(CanonicalEvent.upsert(dto))
            except Exception as exc:  # noqa: BLE001 - optional pipe, keep going
                log.warning("%s %s failed for connection %s: %s", conn.provider, name, conn.id, exc)
                norm.forget_cache()  # rows made inside the rolled-back savepoint are gone
                warnings.append(f"{name}: {str(exc)[:120]}")

        s = norm.stats
        stats = {"guests": s["clients"], "appointments": s["appointments"], "packages": s["packages"],
                 "sales": s["sales"], "staff": s["staff"], "services": s["services"], "inventory": s["inventory"]}
        if warnings:
            stats["warnings"] = warnings
        patients.recompute_stats(db, conn.tenant_id, now)
        mark_synced(conn, stats=stats)
        audit.record(db, conn.tenant_id, "sync", f"{conn.provider} sync finished: {stats['guests']} patients, "
                     f"{stats['appointments']} appointments, {stats['sales']} sales", status="sent", meta=stats)
    except Exception as exc:
        log.exception("sync failed for connection %s", conn.id)
        emit("sync_failed", tenant_id=conn.tenant_id, ref=conn.id, error=exc)
        mark_synced(conn, error=str(exc))
        audit.record(db, conn.tenant_id, "sync_failed", f"{conn.provider} sync failed", status="escalated",
                     meta={"error": str(exc)[:300]})
    finally:
        poller.close()
    return stats


# ---------------------------------------------------------------------------
# Pipe 2: WebhookReceiver
# ---------------------------------------------------------------------------

def ingest_webhook(db: Session, conn: Connection, headers: Mapping[str, str], body: bytes) -> dict:
    """Store, dedupe and apply one webhook delivery. Raises WebhookAuthError for untrusted calls.

    Returns {"status": processed | duplicate | ignored | failed, ...}. A failed event is kept with its payload so
    it can be replayed; we still answer 2xx so the platform does not retry a mapping bug forever.
    """
    receiver = build_webhook_receiver(conn)
    receiver.verify(headers, body)  # raises WebhookAuthError
    key = receiver.event_id(headers, body)[:200]
    if db.scalar(select(IngestEvent.id).where(IngestEvent.dedupe_key == key)):
        return {"status": "duplicate"}
    try:
        payload = json.loads(body)
    except ValueError:
        payload = {"raw": body.decode("utf-8", "replace")[:10000]}
    row = IngestEvent(tenant_id=conn.tenant_id, connection_id=conn.id, provider=conn.provider, pipe="webhook",
                      dedupe_key=key, payload=payload if isinstance(payload, dict) else {"data": payload}, stats={})
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        return {"status": "duplicate"}  # same event arrived twice at once
    mark_webhook_received(conn)
    _apply_stored(db, conn, row, receiver)
    return {"status": row.status, "event_type": row.event_type, "stats": row.stats}


def _apply_stored(db: Session, conn: Connection, row: IngestEvent, receiver=None) -> None:
    receiver = receiver or build_webhook_receiver(conn)
    body = json.dumps(row.payload).encode()
    try:
        with db.begin_nested():
            event_type, events = receiver.parse({}, body)
            row.event_type = event_type[:120]
            if not events:
                row.status = "ignored"
            else:
                norm = Normalizer(db, conn.tenant_id, conn.provider)
                norm.apply(events)
                patients.recompute_stats(db, conn.tenant_id, patient_ids=norm.touched)
                row.stats, row.status, row.error = dict(norm.stats), "processed", None
    except Exception as exc:  # noqa: BLE001 - keep the event for replay
        log.exception("webhook event %s failed", row.id)
        emit("webhook_event_failed", tenant_id=row.tenant_id, ref=row.id, error=exc)
        row.status, row.error = "failed", str(exc)[:500]
    row.processed_at = datetime.now(timezone.utc)


def replay_failed_webhooks(db: Session, conn: Connection, limit: int = 500) -> int:
    """Re-apply stored events that failed (after a mapping fix)."""
    rows = list(db.scalars(select(IngestEvent).where(
        IngestEvent.connection_id == conn.id, IngestEvent.status == "failed").limit(limit)))
    for row in rows:
        _apply_stored(db, conn, row)
    return sum(1 for r in rows if r.status == "processed")


# ---------------------------------------------------------------------------
# Pipe 3: CsvIngestor
# ---------------------------------------------------------------------------

def detect_csv(provider: str, data: bytes) -> str:
    """What the known column names say the file is (client, appointment or sale). Nothing is saved."""
    rows = read_csv(data)
    if not rows:
        raise ValueError("The file has no data rows")
    return build_csv_ingestor(provider, "UTC").detect(rows[0])


def ingest_csv(db: Session, tenant_id: uuid.UUID, provider: str, entity: str, data: bytes, *,
               timezone_name: str = "UTC", connection_id: uuid.UUID | None = None, filename: str = "",
               assume_consent: bool = False) -> dict:
    """Import one export file. `provider` decides the column preset and the `source` the rows are saved under,
    so a Zenoti export merges with Zenoti API data. Returns counts and the first skipped-row messages.

    `assume_consent`: staff confirmed the clients agreed to messages. It applies to the clients this file creates,
    on each channel the file has no consent column for (a Planity export has none); known clients keep theirs."""
    ingestor = build_csv_ingestor(provider, timezone_name)
    if entity != "auto" and entity not in ingestor.entities:
        raise ValueError(f"{provider} CSV import supports: {', '.join(ingestor.entities)}")
    table = read_csv(data)
    known = patients.known_external_ids(db, tenant_id, provider) if assume_consent else set()
    norm = Normalizer(db, tenant_id, provider)
    skipped: list[str] = []
    for item in ingestor.parse(entity, table):
        if isinstance(item, str):
            skipped.append(item)
        else:
            norm.apply_one(item)
    patients.recompute_stats(db, tenant_id, patient_ids=norm.touched)
    stats = {**dict(norm.stats), "skipped": len(skipped)}
    if assume_consent and table:
        fields = [k for k in ("sms_opt_in", "email_opt_in") if not ingestor.has_col(table[0], k)]
        new_ids = {p.id for p in patients.get_patients(db, tenant_id, list(norm.touched)).values()
                   if p.external_id not in known}
        if fields and patients.grant_consent(db, tenant_id, new_ids, fields):
            stats["consent_confirmed"] = len(new_ids)
    digest = hashlib.sha256(data).hexdigest()
    db.add(IngestEvent(tenant_id=tenant_id, connection_id=connection_id, provider=provider, pipe="csv",
                       dedupe_key=f"csv:{tenant_id}:{entity}:{digest}:{uuid.uuid4().hex[:8]}",
                       event_type=f"csv.{entity}", status="processed", stats=stats,
                       payload={"filename": filename[:200], "bytes": len(data)},
                       processed_at=datetime.now(timezone.utc)))
    audit.record(db, tenant_id, "csv_import", f"{provider} CSV import ({entity}): "
                 f"{sum(v for k, v in stats.items() if k != 'skipped')} rows saved, {len(skipped)} skipped",
                 status="sent", meta=stats)
    return {"stats": stats, "skipped": skipped[:20]}


__all__ = ["WebhookAuthError", "detect_csv", "ingest_csv", "ingest_webhook", "replay_failed_webhooks", "sync_connection"]


def scrub_stored_events(db: Session, tenant_id: uuid.UUID, identifiers: list[str]) -> None:
    """Empty the raw webhook payloads that can hold a deleted patient's details. Applied events are never replayed,
    so all of them are emptied. A failed one is kept for replay unless it mentions this patient."""
    wanted = [i.lower() for i in identifiers if i and len(i) >= 4]
    for row in db.scalars(select(IngestEvent).where(IngestEvent.tenant_id == tenant_id, IngestEvent.pipe == "webhook")):
        if row.status != "failed":
            row.payload = {}
        elif any(i in json.dumps(row.payload).lower() for i in wanted):
            row.payload, row.status = {}, "ignored"  # nothing left to replay
    db.flush()
