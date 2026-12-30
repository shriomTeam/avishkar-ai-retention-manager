import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, now_utc


class AuditEvent(Base):
    """Append-only. A database trigger blocks UPDATE and DELETE (see the first migration)."""

    __tablename__ = "audit_events"
    __table_args__ = (UniqueConstraint("tenant_id", "dedupe_key", name="uq_audit_events_dedupe"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)
    actor_type: Mapped[str] = mapped_column(String(16))  # user | system | patient
    actor_id: Mapped[str | None] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(48), index=True)
    # UI status chip: sent | queued | escalated | replied | done
    status: Mapped[str] = mapped_column(String(16), default="done")
    summary: Mapped[str] = mapped_column(Text)
    patient_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    action_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)
    # Set on facts that happen once (a visit, a delivery), so they cannot be written twice.
    dedupe_key: Mapped[str | None] = mapped_column(String(120))
