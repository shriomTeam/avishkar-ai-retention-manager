import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, now_utc


class Translation(Base):
    """A stored translation of one text, for display only. The original text is never changed.

    Kept per clinic. The key is a hash of the source text, so the same text is translated once.
    """

    __tablename__ = "translations"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), primary_key=True)
    lang: Mapped[str] = mapped_column(String(5), primary_key=True)
    source_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
