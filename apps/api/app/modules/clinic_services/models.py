import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, now_utc, uuid_pk

SOURCES = ("rule", "ai", "staff", "file")  # who set the interval last: our rules, the AI, a person, or a services file


class ClinicService(Base):
    """A service the clinic sells: the one list of services, used by Nurture (when a client should come back), by the
    criteria and templates in admin, and by every page that names a service. Filled from the clinic's visit exports,
    from a services file, or by hand on the Services page."""

    # The table keeps its old name for one release, so the version before this one still runs on it and a rollback
    # past this release is safe. Rename it to clinic_services in a later release.
    __tablename__ = "nurture_services"
    __table_args__ = (UniqueConstraint("tenant_id", "key"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    key: Mapped[str] = mapped_column(String(200))  # normalized name (intervals.norm): the same service in every file
    name: Mapped[str] = mapped_column(String(300), default="")
    category: Mapped[str | None] = mapped_column(String(300))
    family: Mapped[str] = mapped_column(String(200), default="")  # services in one reminder group share one cycle
    interval_days: Mapped[int | None] = mapped_column(Integer)  # rebook after; None: no reminder (add-on, one-off)
    is_addon: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    notes: Mapped[str] = mapped_column(Text, default="")  # for the clinic's staff only; never sent to an AI or a patient
    source: Mapped[str] = mapped_column(String(16), default="rule")  # see SOURCES
    reason: Mapped[str] = mapped_column(Text, default="")
    visits: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
