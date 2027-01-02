import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Float, ForeignKey, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class RecoveryPrediction(Base):
    """A weekly record of the Dormant recovery estimate, old and new, so it can be checked against what happened.

    `patient_ids` are the clinic's dormant patients that day (our own ids, nothing else about them). Their completed
    visits in the next 90 days are the actual result."""

    __tablename__ = "recovery_predictions"
    __table_args__ = (UniqueConstraint("tenant_id", "day"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    day: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    industry: Mapped[str] = mapped_column(String(16))
    shown: Mapped[str] = mapped_column(String(8))  # legacy | new: the estimate the clinic saw
    dormant: Mapped[int] = mapped_column(Integer)
    rate: Mapped[float] = mapped_column(Float)  # R of the new estimate
    new_value: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    new_low: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    new_high: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    new_returners: Mapped[float] = mapped_column(Float)
    legacy_value: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    legacy_returners: Mapped[float] = mapped_column(Float)
    patient_ids: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = created_col()
