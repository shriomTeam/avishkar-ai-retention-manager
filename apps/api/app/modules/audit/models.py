import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, now_utc, uuid_pk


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


class AccessLog(Base):
    """One row per request that reached patient data: the clinic's own staff, and Avishkar.

    The audit log is the clinic's narrative of what happened and holds changes. This is the record of who *looked*,
    which an audit log of changes cannot give. Both populations share it so that "who saw this patient" is one
    query: `actor_kind` tells them apart.

    Written in the same transaction as the request, so it records what actually happened: a request that failed
    rolls its row back with the work it did not do. Holds patient ids, never names. No foreign key to tenants or
    users: the record outlives a deleted clinic and a removed member of staff, and keeps the name as it was.
    """

    __tablename__ = "access_log"

    id: Mapped[uuid.UUID] = uuid_pk()
    at: Mapped[datetime] = created_col()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    clinic_name: Mapped[str] = mapped_column(String(200), default="")  # only filled for Avishkar, who span clinics
    actor_kind: Mapped[str] = mapped_column(String(8))  # staff | platform
    email: Mapped[str] = mapped_column(String(320), index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(String(8))  # read | change
    method: Mapped[str] = mapped_column(String(8))
    route: Mapped[str] = mapped_column(String(200), default="")  # the template, for grouping
    path: Mapped[str] = mapped_column(String(300), default="")
    patient_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
