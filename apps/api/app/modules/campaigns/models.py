import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class Campaign(Base):
    """One campaign send (email, text message or both). The unique request id makes a double click or a retry return the same campaign."""

    __tablename__ = "campaigns"
    __table_args__ = (UniqueConstraint("tenant_id", "request_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)  # the template, with {placeholders}
    is_html: Mapped[bool] = mapped_column(Boolean, default=False)
    sms_body: Mapped[str | None] = mapped_column(Text)  # the text-message template, when texts were chosen
    channels: Mapped[str] = mapped_column(String(40), default="email", server_default="email")  # any of "email", "sms", "whatsapp", comma separated
    whatsapp_template_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # the approved wording, when WhatsApp was chosen
    recipients: Mapped[int] = mapped_column(Integer, default=0)
    excluded: Mapped[dict] = mapped_column(JSONB, default=dict)  # reason -> how many were left out
    created_at: Mapped[datetime] = created_col()
