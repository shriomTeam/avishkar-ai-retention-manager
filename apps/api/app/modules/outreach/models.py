import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class Message(Base):
    """Every SMS or email, both directions. Bodies are PHI: keep them out of logs."""

    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"), index=True)
    action_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.actions.id"))
    channel: Mapped[str] = mapped_column(String(8))  # sms | email
    direction: Mapped[str] = mapped_column(String(4))  # out | in
    body: Mapped[str] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(String(200))
    provider: Mapped[str] = mapped_column(String(16))  # twilio | sendgrid | mock
    provider_message_id: Mapped[str | None] = mapped_column(String(128), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued | sent | delivered | failed | received
    error: Mapped[str | None] = mapped_column(String(200))
    sentiment: Mapped[str | None] = mapped_column(String(16))  # replies: positive | neutral | negative
    # Stops a second send of the same action, even if the queue delivers the task twice.
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    created_at: Mapped[datetime] = created_col()
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
