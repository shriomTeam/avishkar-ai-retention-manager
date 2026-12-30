import csv
import io
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditEvent

# UI filter chips -> event types
GROUPS = {
    "approvals": ["approval", "edit", "skip"],
    "sent": ["message_sent", "email_sent", "call_done"],
    "replies": ["reply_received"],
    "escalations": ["escalation", "blocked", "not_confirmed"],
}

# Events that only build a patient's timeline. The Audit log leaves them out: one upload writes thousands.
HISTORY_ONLY = {
    "reply": "Reply received", "delivered": "Message delivered", "help_text_sent": "Help text sent",
    "opt_out": "Opted out", "opt_in": "Opted back in",
    "record_added": "Client added", "record_changed": "Client details changed",
    "booked": "Booking", "booking_changed": "Booking changed", "booking_cancelled": "Booking cancelled",
    "no_show": "Did not come", "visit": "Visit",
}


def record(
    db: Session,
    tenant_id: uuid.UUID,
    event_type: str,
    summary: str,
    *,
    status: str = "done",  # sent | queued | escalated | replied | done. "queued" only when something is still waiting
    actor_type: str = "system",
    actor_id: str | None = None,
    patient_id: uuid.UUID | None = None,
    action_id: uuid.UUID | None = None,
    meta: dict | None = None,
) -> AuditEvent:
    """Write one audit event in the caller's transaction. Never log phone, email or message bodies in meta."""
    if patient_id:
        # " - " is what followed the name in old entries, and scrub_names removes everything before it.
        summary = summary.replace(" - ", ": ")
    ev = AuditEvent(
        tenant_id=tenant_id, event_type=event_type, summary=summary, status=status,
        actor_type=actor_type, actor_id=actor_id and actor_id[:64], patient_id=patient_id, action_id=action_id, meta=meta or {},
    )
    db.add(ev)
    return ev


def scrub_names(db: Session) -> int:
    """Remove names and provider error texts from entries written the old way ("Full Name - what happened").

    The migration did this once, but the old version of the app keeps running for a few minutes after it, so a deploy
    runs it again. Safe to repeat. Returns how many entries changed. The log refuses edits, so its trigger is off for
    this transaction only; that needs the database user that owns the table."""
    db.execute(text("ALTER TABLE retention.audit_events DISABLE TRIGGER USER"))
    changed = sum(db.execute(text(sql)).rowcount for sql in (
        "UPDATE retention.audit_events SET summary = regexp_replace(summary, '^.* - ', '') "
        "WHERE patient_id IS NOT NULL AND summary LIKE '% - %'",
        # The new app keeps only the error's class name for a failed sync, which is left as it is.
        "UPDATE retention.audit_events SET meta = meta - 'error' WHERE meta ? 'error' AND (event_type = "
        "'delivery_failed' OR (event_type = 'sync_failed' AND meta->>'error' !~ '^[A-Za-z_]+$'))",
        "UPDATE retention.audit_events SET meta = meta - 'reason' WHERE event_type = 'send_failed' AND meta ? 'reason'",
    ))
    db.execute(text("ALTER TABLE retention.audit_events ENABLE TRIGGER USER"))
    return changed


def history_values(tenant_id: uuid.UUID, patient_id: uuid.UUID, event_type: str, *, key: str | None = None,
                   at: datetime | None = None, action_id: uuid.UUID | None = None, meta: dict | None = None) -> dict:
    """One timeline event, ready to insert. `meta` holds ids and field names only: never a name, a contact detail, a
    value from a file or message text. With a `key`, writing the same fact again does nothing."""
    return {"tenant_id": tenant_id, "patient_id": patient_id, "event_type": event_type, "action_id": action_id,
            "actor_type": "system", "summary": HISTORY_ONLY[event_type], "dedupe_key": key, "meta": meta or {},
            "ts": at or datetime.now(timezone.utc)}


def add_history(db: Session, events: list[dict]) -> None:
    """Insert events made by history_values, many to a statement."""
    stmt = insert(AuditEvent).on_conflict_do_nothing(constraint="uq_audit_events_dedupe")
    for i in range(0, len(events), 1000):
        db.execute(stmt, events[i:i + 1000])


def history(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID, event_type: str, **kwargs) -> None:
    """Add one timeline event (see history_values)."""
    add_history(db, [history_values(tenant_id, patient_id, event_type, **kwargs)])


def for_patient(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID, types: list[str], limit: int = 500) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(
        AuditEvent.tenant_id == tenant_id, AuditEvent.patient_id == patient_id, AuditEvent.event_type.in_(types))
        .order_by(AuditEvent.ts.desc(), AuditEvent.id.desc()).limit(limit)))


def all_for_patient(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant_id, AuditEvent.patient_id == patient_id)
                           .order_by(AuditEvent.ts, AuditEvent.id)))


def query(db: Session, tenant_id: uuid.UUID, group: str | None = None, days: int = 7, limit: int = 200) -> list[AuditEvent]:
    stmt = select(AuditEvent).where(
        AuditEvent.tenant_id == tenant_id,
        AuditEvent.ts >= datetime.now(timezone.utc) - timedelta(days=days),
        AuditEvent.event_type.not_in(list(HISTORY_ONLY)),
    )
    if group in GROUPS:
        stmt = stmt.where(AuditEvent.event_type.in_(GROUPS[group]))
    return list(db.scalars(stmt.order_by(AuditEvent.ts.desc()).limit(limit)))


def display(e: AuditEvent, names: dict) -> str:
    """Entries hold the patient's id only. The name is put in front when the log is read, so it follows a rename
    and disappears when the patient is anonymised."""
    name = names.get(e.patient_id)
    return f"{name} - {e.summary}" if name else e.summary


def has_event(db: Session, tenant_id: uuid.UUID, event_type: str) -> bool:
    return db.scalar(select(AuditEvent.id).where(
        AuditEvent.tenant_id == tenant_id, AuditEvent.event_type == event_type).limit(1)) is not None


def to_csv(events: list[AuditEvent], names: dict | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["timestamp_utc", "event_type", "status", "actor_type", "actor_id", "summary"])
    for e in events:
        w.writerow([e.ts.isoformat(), e.event_type, e.status, e.actor_type, e.actor_id or "", _csv_safe(display(e, names or {}))])
    return buf.getvalue()


def _csv_safe(v: str) -> str:
    # Stop spreadsheet formula injection from patient-supplied text.
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v


def to_pdf(events: list[AuditEvent], title: str, names: dict | None = None) -> bytes:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), title=title)
    styles = getSampleStyleSheet()
    rows = [["Time (UTC)", "Event", "Status", "Actor", "Summary"]]
    for e in events:
        rows.append([
            e.ts.strftime("%Y-%m-%d %H:%M"), e.event_type, e.status, e.actor_id or e.actor_type,
            Paragraph(display(e, names or {}).replace("&", "&amp;").replace("<", "&lt;"), styles["BodyText"]),
        ])
    table = Table(rows, colWidths=[90, 90, 60, 100, 440], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), (0.95, 0.95, 0.95)), ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.25, (0.8, 0.8, 0.8)),
    ]))
    doc.build([Paragraph(title, styles["Title"]), Spacer(1, 8), table])
    return buf.getvalue()
