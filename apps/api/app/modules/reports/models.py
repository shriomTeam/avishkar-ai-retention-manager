import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class Outcome(Base):
    """A booking that follows our outreach. One row per appointment."""

    __tablename__ = "outcomes"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.actions.id"))
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"))
    appointment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.appointments.id"), unique=True)
    action_kind: Mapped[str] = mapped_column(String(32))
    service_name: Mapped[str] = mapped_column(String(200), default="")
    provider_name: Mapped[str | None] = mapped_column(String(120))
    booked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revenue: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)  # filled when the visit is closed
    created_at: Mapped[datetime] = created_col()
