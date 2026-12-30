import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class WhatsAppApp(Base):
    """Our own app at a provider that serves all clinics (one row per provider). Set by a platform admin."""

    __tablename__ = "whatsapp_apps"

    provider: Mapped[str] = mapped_column(String(16), primary_key=True)
    app_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200), default="")
    secrets_enc: Mapped[str] = mapped_column(Text)  # Fernet encrypted JSON: app_secret, verify_token
    updated_by: Mapped[str] = mapped_column(String(320), default="")
    updated_at: Mapped[datetime] = created_col()


class WhatsAppAccount(Base):
    """Which provider a clinic uses, and its account there. No row: the server's default (WHATSAPP_PROVIDER)."""

    __tablename__ = "whatsapp_accounts"
    __table_args__ = (UniqueConstraint("tenant_id"), Index("uq_whatsapp_accounts_sender", "sender_ref", unique=True))

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"))
    provider: Mapped[str] = mapped_column(String(16))  # a key of service.PROVIDERS
    number: Mapped[str | None] = mapped_column(String(32))  # what patients see, +33612345678
    account_ref: Mapped[str | None] = mapped_column(String(64), index=True)  # Meta: WhatsApp Business Account ID
    sender_ref: Mapped[str | None] = mapped_column(String(64))  # Meta: phone number ID
    token_enc: Mapped[str | None] = mapped_column(Text)  # Fernet encrypted. Never returned by the API
    info: Mapped[dict] = mapped_column(JSONB, default=dict)  # verified_name, quality, token_expires_at
    problem: Mapped[str | None] = mapped_column(String(300))  # what the provider told us is wrong
    updated_by: Mapped[str] = mapped_column(String(320), default="")
    updated_at: Mapped[datetime] = created_col()
