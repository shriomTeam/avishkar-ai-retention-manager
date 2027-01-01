import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class Tenant(Base):
    """One medspa. Every other table carries tenant_id."""

    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(200))
    location: Mapped[str] = mapped_column(String(200), default="")
    timezone: Mapped[str] = mapped_column(String(64), default="America/Phoenix")
    # Twilio sender for this clinic; used to route inbound replies.
    sms_from_number: Mapped[str | None] = mapped_column(String(32), unique=True)
    # The clinic's WhatsApp sender. Set = WhatsApp is offered on patient cards.
    whatsapp_from_number: Mapped[str | None] = mapped_column(String(32), unique=True)
    hipaa_baa_signed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Off: no Avishkar person can open this clinic, whoever is on the platform staff list.
    platform_access_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)  # per-tenant overrides of business defaults
    created_at: Mapped[datetime] = created_col()


class Role(Base):
    """A role an owner made for their clinic. `permissions`: names from app.core.permissions.GRANTABLE."""

    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    permissions: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = created_col()


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("email"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    email: Mapped[str] = mapped_column(String(320))
    name: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[str] = mapped_column(String(16), default="staff")  # owner | staff (front desk) | custom
    custom_role_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.roles.id"))
    created_at: Mapped[datetime] = created_col()
