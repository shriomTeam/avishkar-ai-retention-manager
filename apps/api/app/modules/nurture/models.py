import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, now_utc, uuid_pk


def _tenant_fk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)


class NurtureService(Base):
    """A service the clinic sells, as named in its exports, and how long until the client should come back."""

    __tablename__ = "nurture_services"
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    key: Mapped[str] = mapped_column(String(200))  # normalized service name
    name: Mapped[str] = mapped_column(String(300), default="")
    category: Mapped[str | None] = mapped_column(String(300))
    family: Mapped[str] = mapped_column(String(200), default="")  # services in one family share one reminder cycle
    interval_days: Mapped[int | None] = mapped_column(Integer)  # None: no reminder (add-on, one-off)
    is_addon: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(16), default="rule")  # rule | ai | staff
    reason: Mapped[str] = mapped_column(Text, default="")
    visits: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class NurtureJourney(Base):
    """One client in one treatment family: where they are in the cycle and which steps went out this cycle.
    A new visit starts a new cycle (the steps are reset)."""

    __tablename__ = "nurture_journeys"
    __table_args__ = (UniqueConstraint("tenant_id", "patient_id", "family"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"), index=True)
    family: Mapped[str] = mapped_column(String(200))
    service_name: Mapped[str] = mapped_column(String(300), default="")  # the last service in this family
    last_visit_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    interval_days: Mapped[int] = mapped_column(Integer)
    due_on: Mapped[date] = mapped_column(Date, index=True)
    next_appt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # thanks | waiting | due_soon | due | overdue | lapsed | rebooked | paused
    stage: Mapped[str] = mapped_column(String(16), default="waiting", index=True)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)  # staff stopped this journey
    # {"thanks": {"action_id", "at"}, "reminder": {...}, "followup": {...}, "call": {...}} for this cycle
    steps: Mapped[dict] = mapped_column(JSONB, default=dict)
    rebooked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # last cycle ended in a booking
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)


class NurtureImport(Base):
    """One uploaded file: which sheet and columns were used, and what came of it. The mapping is reused for the
    next file with the same columns."""

    __tablename__ = "nurture_imports"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    filename: Mapped[str] = mapped_column(String(200), default="")
    sheet: Mapped[str] = mapped_column(String(200), default="")
    signature: Mapped[str] = mapped_column(String(64), index=True)
    mapping: Mapped[dict] = mapped_column(JSONB, default=dict)
    options: Mapped[dict] = mapped_column(JSONB, default=dict)
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_by: Mapped[str] = mapped_column(String(320), default="")
    created_at: Mapped[datetime] = created_col()
