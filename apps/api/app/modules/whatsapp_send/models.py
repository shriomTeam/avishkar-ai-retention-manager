import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col


class WhatsAppApp(Base):
    """Our own app at a provider that serves all clinics (one row per provider). Set by a platform admin, for a server
    that has no META_* settings of its own (see service.meta_keys)."""

    __tablename__ = "whatsapp_apps"

    provider: Mapped[str] = mapped_column(String(16), primary_key=True)
    app_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200), default="")
    secrets_enc: Mapped[str] = mapped_column(Text)  # Fernet encrypted JSON: app_secret, verify_token
    updated_by: Mapped[str] = mapped_column(String(320), default="")
    updated_at: Mapped[datetime] = created_col()


class WhatsAppProvider(Base):
    """Which provider a clinic sends through. No row: the server's default (WHATSAPP_PROVIDER).
    With "meta", the number and the token are in the clinic's live row of whatsapp_accounts (whatsapp_connect)."""

    __tablename__ = "whatsapp_providers"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(16))  # a key of service.PROVIDERS
    by_admin: Mapped[bool] = mapped_column(Boolean, default=False)  # False: the owner connected the number with Connect WhatsApp
    updated_by: Mapped[str] = mapped_column(String(320), default="")
    updated_at: Mapped[datetime] = created_col()
