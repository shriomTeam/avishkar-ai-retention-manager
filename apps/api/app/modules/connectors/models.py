import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class Connection(Base):
    """One clinic's link to one platform. Holds the credentials and the state of every pipe."""

    __tablename__ = "connections"
    __table_args__ = (UniqueConstraint("tenant_id", "provider"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | error | disconnected
    # Fernet encrypted. Never returned by the API. A plain key for single-key platforms (Zenoti), or a JSON object
    # of all credential fields for platforms that need several (see service.get_credentials).
    api_key_enc: Mapped[str] = mapped_column(Text)
    center_id: Mapped[str] = mapped_column(String(64))
    center_name: Mapped[str] = mapped_column(String(200), default="")
    # Non-secret, platform-specific settings (e.g. webhook signature header, site id).
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    sync_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # set while a sync runs
    last_stats: Mapped[dict] = mapped_column(JSONB, default=dict)  # counts from the last finished sync
    # Webhook pipe: the random token in the receiving URL, and an optional signing secret (Fernet encrypted).
    webhook_token: Mapped[str | None] = mapped_column(String(64), unique=True)
    webhook_secret_enc: Mapped[str | None] = mapped_column(Text)
    last_webhook_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_col()
