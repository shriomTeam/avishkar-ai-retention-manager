import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class IngestEvent(Base):
    """Inbox for pushed and uploaded data (webhook calls, CSV files).

    Webhooks: one row per delivery. `dedupe_key` makes platform retries harmless, and the raw payload lets us
    replay an event after a mapping fix. CSV: one row per file, with counts (rows are not kept).
    """

    __tablename__ = "ingest_events"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    connection_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.connections.id"))
    provider: Mapped[str] = mapped_column(String(32))
    pipe: Mapped[str] = mapped_column(String(16))  # webhook | csv
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    event_type: Mapped[str] = mapped_column(String(120), default="")
    status: Mapped[str] = mapped_column(String(16), default="received")  # received | processed | ignored | failed
    payload: Mapped[dict | None] = mapped_column(JSONB)
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = created_col()
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
