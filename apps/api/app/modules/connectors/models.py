import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class Connection(Base):
    __tablename__ = "connections"
    __table_args__ = (UniqueConstraint("tenant_id", "provider"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | error | disconnected
    api_key_enc: Mapped[str] = mapped_column(Text)  # Fernet encrypted. Never returned by the API.
    center_id: Mapped[str] = mapped_column(String(64))
    center_name: Mapped[str] = mapped_column(String(200), default="")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    sync_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # set while a sync runs
    last_stats: Mapped[dict] = mapped_column(JSONB, default=dict)  # counts from the last finished sync
    created_at: Mapped[datetime] = created_col()
