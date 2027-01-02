import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk

LIVE = "status != 'disconnected'"


class WhatsAppAccount(Base):
    """One clinic's own WhatsApp number at Meta, connected through Embedded Signup or with keys from the admin panel
    (see whatsapp_send).

    A row is live until it is disconnected. Disconnecting keeps the row as history and frees the number.
    The token and the PIN are Fernet encrypted and never leave the server: nothing in the API returns them.
    """

    __tablename__ = "whatsapp_accounts"
    __table_args__ = (
        Index("uq_wa_live_tenant", "tenant_id", unique=True, postgresql_where=text(LIVE)),
        Index("uq_wa_live_phone", "phone_number_id", unique=True, postgresql_where=text(LIVE)),
        Index("uq_wa_live_waba", "waba_id", unique=True, postgresql_where=text(LIVE)),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True
    )
    waba_id: Mapped[str] = mapped_column(String(40))
    phone_number_id: Mapped[str] = mapped_column(String(40))
    business_id: Mapped[str | None] = mapped_column(String(40))  # the business portfolio, when Meta says
    display_number: Mapped[str | None] = mapped_column(String(40))
    verified_name: Mapped[str | None] = mapped_column(String(200))
    # connecting | connected | needs_attention | needs_reconnect | disconnected
    status: Mapped[str] = mapped_column(String(20), default="connecting")
    coexistence: Mapped[bool] = mapped_column(Boolean, default=False)
    # Coexistence only: when the clinic came through Meta's flow, and the two syncs Meta wants within 24 hours of it.
    # pending | sending | requested | failed | unconfirmed | expired, and for history also: declined
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    contacts_sync_state: Mapped[str | None] = mapped_column(String(12))
    contacts_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the last try
    history_sync_state: Mapped[str | None] = mapped_column(String(12))
    history_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_enc: Mapped[str | None] = mapped_column(Text)
    pin_enc: Mapped[str | None] = mapped_column(Text)
    # One timestamp per finished step, so a retry skips what is done.
    token_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    webhook_subscribed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_step: Mapped[str | None] = mapped_column(String(20))
    last_error: Mapped[str | None] = mapped_column(String(40))  # a short code, never text from Meta
    quality: Mapped[str | None] = mapped_column(String(16))  # Meta's rating of the number, read when an admin saves keys
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # empty: it does not end
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # the last regular check with Meta
    connected_by: Mapped[str | None] = mapped_column(String(200))
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_col()


class WhatsAppWebhookSeen(Base):
    """A fingerprint of each webhook body already handled, so Meta's repeats do nothing. Holds no content."""

    __tablename__ = "whatsapp_webhook_seen"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    seen_at: Mapped[datetime] = created_col()
