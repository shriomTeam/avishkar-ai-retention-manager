import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, SmallInteger, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class MessageTemplate(Base):
    """One version of one message template of one clinic. The wording of a row never changes: new wording is a new row, so every sent
    message traces to the exact text. Holds no patient data. Only `approved` rows are ever picked."""

    __tablename__ = "message_templates"
    __table_args__ = (
        UniqueConstraint("family_id", "version"),
        Index("ix_message_templates_pick", "tenant_id", "status", "purpose", "channel", "language", "segment_key"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    family_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)  # shared by all versions of a template
    version: Mapped[int] = mapped_column(Integer, default=1)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"))
    purpose: Mapped[str] = mapped_column(String(16))
    channel: Mapped[str] = mapped_column(String(8))  # sms | email | whatsapp | call (a script staff read out)
    language: Mapped[str] = mapped_column(String(4))
    level: Mapped[int] = mapped_column(SmallInteger)  # 1 most specific ... 5 universal
    segment_key: Mapped[str] = mapped_column(String(160))
    variant: Mapped[str] = mapped_column(String(2), default="A")
    subject: Mapped[str | None] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    required_slots: Mapped[list] = mapped_column(JSONB, default=list)
    tags: Mapped[dict] = mapped_column(JSONB, default=dict)  # treatment/category, window, tier, injector, language, channel
    status: Mapped[str] = mapped_column(String(12), default="in_review")  # in_review | approved | rejected | retired
    source: Mapped[str] = mapped_column(String(12), default="clinic")  # ai | clinic (written by hand) | starter
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(320), default="")
    created_at: Mapped[datetime] = created_col()
    reviewed_by: Mapped[str | None] = mapped_column(String(320))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reject_reason: Mapped[str | None] = mapped_column(String(300))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # WhatsApp only: Meta approves the exact wording too, after the admin (see whatsapp.py). Not picked before that.
    wa_body: Mapped[str | None] = mapped_column(Text)  # the wording Meta was asked about, with the clinic's own greeting
    wa_sid: Mapped[str | None] = mapped_column(String(120))  # the provider's id of that wording (Meta: name/language)
    wa_account: Mapped[str | None] = mapped_column(String(80))  # who was asked, see whatsapp_send.Gateway.account. Means nothing to another one
    wa_status: Mapped[str | None] = mapped_column(String(12))  # pending | approved | rejected | paused | disabled | error
    wa_reason: Mapped[str | None] = mapped_column(String(300))
    wa_category: Mapped[str | None] = mapped_column(String(16))  # marketing | utility: what we asked for, then what Meta decided
    wa_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TemplateCriteria(Base):
    """Which patients a group of messages is for: a purpose and a segment. Every template belongs to one, by those two
    fields. Fixed choices only, plus a name that only admins see: never sent to the AI, a patient or the clinic."""

    __tablename__ = "template_criteria"
    __table_args__ = (UniqueConstraint("tenant_id", "purpose", "segment_key"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"))
    purpose: Mapped[str] = mapped_column(String(16))
    level: Mapped[int] = mapped_column(SmallInteger)
    segment_key: Mapped[str] = mapped_column(String(160))
    name: Mapped[str] = mapped_column(String(80), default="")  # empty: the page describes the choices
    created_by: Mapped[str] = mapped_column(String(320), default="")
    created_at: Mapped[datetime] = created_col()
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TemplateJob(Base):
    """One request to the AI for drafts: exactly what was sent, and what came back and was dropped. No patient data."""

    __tablename__ = "template_jobs"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    level: Mapped[int] = mapped_column(SmallInteger)
    segment_key: Mapped[str] = mapped_column(String(160))
    trigger: Mapped[str] = mapped_column(String(16), default="manual")
    batch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # the same for requests sent in one AI call
    prompt: Mapped[dict] = mapped_column(JSONB, default=dict)  # the fields sent, as sent
    model: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(12), default="done")  # ready (shown, not sent yet) | done | failed
    kept: Mapped[int] = mapped_column(Integer, default=0)
    dropped: Mapped[list] = mapped_column(JSONB, default=list)  # [{"subject", "body", "reasons"}]
    created_by: Mapped[str] = mapped_column(String(320), default="")
    created_at: Mapped[datetime] = created_col()
