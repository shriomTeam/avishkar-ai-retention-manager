import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class Message(Base):
    """Every SMS, WhatsApp message or email, both directions. Bodies are PHI: keep them out of logs."""

    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"), index=True)
    action_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.actions.id"))
    channel: Mapped[str] = mapped_column(String(8))  # sms | whatsapp | email
    direction: Mapped[str] = mapped_column(String(4))  # out | in
    body: Mapped[str] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(String(200))
    provider: Mapped[str] = mapped_column(String(16))  # twilio | sendgrid | meta | mock | whatsapp_phone (typed on the clinic's phone)
    provider_message_id: Mapped[str | None] = mapped_column(String(128), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued | sending | sent | unconfirmed | delivered | failed | received
    error: Mapped[str | None] = mapped_column(String(200))
    sentiment: Mapped[str | None] = mapped_column(String(16))  # replies: positive | neutral | negative
    # WhatsApp only. Set when delivered, with the rate in force then (see the whatsapp module). No cost: unpriced.
    wa_country: Mapped[str | None] = mapped_column(String(2))
    wa_category: Mapped[str | None] = mapped_column(String(16))  # set by whoever sends it
    wa_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    wa_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    wa_currency: Mapped[str | None] = mapped_column(String(3))
    wa_delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Stops a second send of the same action, even if the queue delivers the task twice.
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    created_at: Mapped[datetime] = created_col()
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
