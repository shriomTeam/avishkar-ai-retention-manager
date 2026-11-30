import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, now_utc


class BrandProfile(Base):
    """A clinic's brand voice and knowledge base. One row per clinic; the AI reads it for every draft."""

    __tablename__ = "brand_profiles"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), primary_key=True)
    profile: Mapped[dict] = mapped_column(JSONB, default=dict)  # a BrandVoice, validated before it is stored
    version: Mapped[int] = mapped_column(Integer, default=1)  # goes up on every save, shown in the audit log
    updated_by: Mapped[str] = mapped_column(String(320), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
