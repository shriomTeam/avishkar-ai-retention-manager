import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk

OPEN_STATUSES = ("pending_ai", "awaiting_approval", "approved", "sent")


class Action(Base):
    """One recommended retention step for one patient. PostgreSQL owns its state."""

    __tablename__ = "actions"
    __table_args__ = (
        # One open action per patient and kind. Makes the rule engine safe to run twice or in parallel.
        # Per channel, so one card can go out as text and email (and a call task) for the same patient.
        Index("uq_actions_open", "tenant_id", "patient_id", "kind", "channel", unique=True,
              postgresql_where=text("status in ('pending_ai','awaiting_approval','approved','sent')")),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # reactivation | recall | package_expiry | service_recovery
    source: Mapped[str] = mapped_column(String(16), default="rules")  # rules | manual | reply
    variant: Mapped[str] = mapped_column(String(16), default="standard")  # note colour: standard | recovery ...
    badge_type: Mapped[str] = mapped_column(String(16), default="watch")
    badge_label: Mapped[str] = mapped_column(String(32), default="Watch")
    channel: Mapped[str] = mapped_column(String(16))  # sms | email | whatsapp | call | in_person
    status: Mapped[str] = mapped_column(String(24), default="pending_ai", index=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    context: Mapped[str] = mapped_column(Text, default="")
    # Structured facts for the AI and the templates, e.g. a nurture step's treatment and due date
    meta: Mapped[dict] = mapped_column(JSONB, default=dict)
    action_text: Mapped[str] = mapped_column(Text, default="")

    # What staff review
    draft_subject: Mapped[str | None] = mapped_column(String(200))
    draft_body: Mapped[str | None] = mapped_column(Text)
    call_script: Mapped[str | None] = mapped_column(Text)
    # The finished text for every channel, so staff can switch Text / Email / Call without waiting:
    # {"sms": {"body", "template_id", "level"}, "email": {"subject", "body", ...}, "call": {"summary", "script"}}
    drafts: Mapped[dict] = mapped_column(JSONB, default=dict)
    # Channels staff ticked on the card, e.g. ["sms", "email", "call"]. Empty = just `channel`.
    channels: Mapped[list] = mapped_column(JSONB, default=list)
    sentiment: Mapped[str | None] = mapped_column(String(16))
    ai_model: Mapped[str | None] = mapped_column(String(64))
    ai_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    # The approved template behind the text on the card, and how specific it was (1 exact segment ... 5 universal)
    template_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    template_level: Mapped[int | None] = mapped_column(SmallInteger)

    # Human review
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[str | None] = mapped_column(String(320))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    skipped_by: Mapped[str | None] = mapped_column(String(320))
    call_outcome: Mapped[str | None] = mapped_column(String(32))

    # Execution
    block_reason: Mapped[str | None] = mapped_column(String(64))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    due_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = created_col()

    # Today list (kind "outreach"): the score and why, plus what happened after staff acted.
    score: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text, default="")
    listed_on: Mapped[date | None] = mapped_column(Date)  # clinic day the patient first appeared on Today
    attempts: Mapped[int] = mapped_column(Integer, default=0)  # calls with no answer
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    booked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # patient booked after being contacted
    skip_reason: Mapped[str | None] = mapped_column(String(24))  # wrong_number | not_interested | other
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # staff took the patient off Skipped
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)  # a bulk email campaign
    # The same on every message approved together from one card, new at each approval: the weekly limit counts them as one
    send_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class MessageFeedback(Base):
    """What a clinic's people did with one suggested message: sent as written, changed first, or swapped for another. The
    new wording is kept only when staff chose to share it, with places such as {first_name} where the patient's details were
    (see service.record_feedback)."""

    __tablename__ = "message_feedback"
    __table_args__ = (UniqueConstraint("action_id", "template_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)
    action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.actions.id", ondelete="CASCADE"))
    template_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    decision: Mapped[str] = mapped_column(String(8))  # used | edited | swapped
    reason: Mapped[str | None] = mapped_column(String(12))  # why staff changed it, see service.EDIT_REASONS
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_col()


class TodayState(Base):
    """Which clinic day the Today list was last filled, and how many places were filled that day.
    Places freed later the same day (contacted, booked, skipped) wait for tomorrow."""

    __tablename__ = "today_state"

    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), primary_key=True)
    day: Mapped[date | None] = mapped_column(Date)
    filled: Mapped[int] = mapped_column(Integer, default=0)


class Outbox(Base):
    """Transactional outbox: written in the same transaction as the approval. The dispatcher submits the task."""

    __tablename__ = "outbox"
    __table_args__ = (UniqueConstraint("action_id", "kind"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    action_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.actions.id"))
    kind: Mapped[str] = mapped_column(String(16), default="send")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending | dispatched
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # optional: send later
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_col()
