import csv
import io
import re
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditEvent

# UI filter chips -> event types
GROUPS = {
    "approvals": ["approval", "edit", "skip"],
    "sent": ["message_sent", "email_sent", "call_done"],
    "replies": ["reply_received"],
    "escalations": ["escalation", "blocked"],
}


# A log entry can never be changed, so it must not hold what a patient may ask us to delete. A summary says
# PATIENT where the name goes, and the name is looked up when the log is read.
PATIENT = "{patient}"
DELETED_PATIENT = "Deleted patient"
_EMAIL = re.compile(r"[^\s@<>'\"]+@[^\s@<>'\"]+\.\w+")
_PHONE = re.compile(r"\+\d[\d ().-]{7,}\d")


def _scrub(value):
    """Provider errors can quote the number or address they refused."""
    if isinstance(value, str):
        return _PHONE.sub("[number]", _EMAIL.sub("[email]", value))
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in value.items()}
    return value


def summary_text(event: AuditEvent, names: dict[uuid.UUID, str]) -> str:
    return event.summary.replace(PATIENT, names.get(event.patient_id) or DELETED_PATIENT)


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
    ev = AuditEvent(
        tenant_id=tenant_id, event_type=event_type, summary=summary, status=status,
        actor_type=actor_type, actor_id=actor_id and actor_id[:64], patient_id=patient_id, action_id=action_id, meta=_scrub(meta or {}),
    )
    db.add(ev)
    return ev


def query(db: Session, tenant_id: uuid.UUID, group: str | None = None, days: int = 7, limit: int = 200) -> list[AuditEvent]:
    stmt = select(AuditEvent).where(
        AuditEvent.tenant_id == tenant_id,
        AuditEvent.ts >= datetime.now(timezone.utc) - timedelta(days=days),
    )
    if group in GROUPS:
        stmt = stmt.where(AuditEvent.event_type.in_(GROUPS[group]))
    return list(db.scalars(stmt.order_by(AuditEvent.ts.desc()).limit(limit)))


def for_patient(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == tenant_id, AuditEvent.patient_id == patient_id)
                           .order_by(AuditEvent.ts)))


def to_csv(events: list[AuditEvent], text: Callable[[AuditEvent], str]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["timestamp_utc", "event_type", "status", "actor_type", "actor_id", "summary"])
    for e in events:
        w.writerow([e.ts.isoformat(), e.event_type, e.status, e.actor_type, e.actor_id or "", _csv_safe(text(e))])
    return buf.getvalue()


def _csv_safe(v: str) -> str:
    # Stop spreadsheet formula injection from patient-supplied text.
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v


def to_pdf(events: list[AuditEvent], title: str, text: Callable[[AuditEvent], str]) -> bytes:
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
            Paragraph(text(e).replace("&", "&amp;").replace("<", "&lt;"), styles["BodyText"]),
        ])
    table = Table(rows, colWidths=[90, 90, 60, 100, 440], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), (0.95, 0.95, 0.95)), ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), 0.25, (0.8, 0.8, 0.8)),
    ]))
    doc.build([Paragraph(title, styles["Title"]), Spacer(1, 8), table])
    return buf.getvalue()
