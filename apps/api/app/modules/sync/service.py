import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.modules import audit, patients
from app.modules.connectors import Connection, GuestDTO, build_connector, mark_synced

log = logging.getLogger(__name__)

HISTORY_DAYS = 365   # first sync: how far back to read appointments
FUTURE_DAYS = 60     # always: how far ahead to read booked appointments
OVERLAP_DAYS = 8     # later syncs re-read the last days to catch status changes
PACKAGE_CAP = 300    # package calls per run (Zenoti allows 60 calls a minute)


def sync_connection(db: Session, conn: Connection, now: datetime | None = None) -> dict:
    """Pull one PMS connection into the patients tables. Safe to run again (upserts)."""
    now = now or datetime.now(timezone.utc)
    connector = build_connector(conn)
    stats = {"guests": 0, "appointments": 0, "packages": 0}
    try:
        first = conn.last_synced_at is None
        since = None if first else conn.last_synced_at - timedelta(days=1)
        start = now - timedelta(days=HISTORY_DAYS if first else OVERLAP_DAYS)
        end = now + timedelta(days=FUTURE_DAYS)

        ids: dict[str, object] = {}  # external guest id -> Patient

        def save_guest(g: GuestDTO):
            p = patients.upsert_patient(
                db, conn.tenant_id, conn.provider, g.external_id,
                first_name=g.first_name, last_name=g.last_name, email=g.email,
                phone=patients.normalize_us_phone(g.phone),
                sms_opt_in=g.sms_opt_in, email_opt_in=g.email_opt_in,
            )
            ids[g.external_id] = p
            stats["guests"] += 1
            return p

        # The guest list has no consent flags, so read details for each guest that changed.
        for g in connector.iter_guests(conn.center_id, since):
            save_guest(connector.get_guest(g.external_id))

        touched: set[str] = set()
        for a in connector.iter_appointments(conn.center_id, start, end):
            patient = ids.get(a.guest_external_id) or _load_or_fetch(db, conn, connector, a.guest_external_id, save_guest)
            patients.upsert_appointment(
                db, conn.tenant_id, conn.provider, a.external_id, patient_id=patient.id,
                service_name=a.service_name, provider_name=a.provider_name, start_at=a.start_at,
                booked_at=a.booked_at, status=a.status, price=a.price,
            )
            touched.add(a.guest_external_id)
            stats["appointments"] += 1

        for ext_id in list(touched)[:PACKAGE_CAP]:
            patient = ids.get(ext_id) or _load_or_fetch(db, conn, connector, ext_id, save_guest)
            for pk in connector.list_packages(ext_id, conn.center_id):
                patients.upsert_package(
                    db, conn.tenant_id, conn.provider, pk.external_id, patient_id=patient.id, kind=pk.kind,
                    name=pk.name, sessions_remaining=pk.sessions_remaining, expires_at=pk.expires_at, active=pk.active,
                )
                stats["packages"] += 1

        patients.recompute_stats(db, conn.tenant_id, now)
        mark_synced(conn, stats=stats)
        audit.record(db, conn.tenant_id, "sync", f"{conn.provider} sync finished: {stats['guests']} patients, "
                     f"{stats['appointments']} appointments", status="sent", meta=stats)
    except Exception as exc:
        log.exception("sync failed for connection %s", conn.id)
        mark_synced(conn, error=str(exc))
        audit.record(db, conn.tenant_id, "sync_failed", f"{conn.provider} sync failed", status="escalated",
                     meta={"error": str(exc)[:300]})
    finally:
        close = getattr(connector, "close", None)
        if close:
            close()
    return stats


def _load_or_fetch(db, conn, connector, external_id, save_guest):
    existing = patients.find_patient_by_external(db, conn.tenant_id, conn.provider, external_id)
    return existing or save_guest(connector.get_guest(external_id))
