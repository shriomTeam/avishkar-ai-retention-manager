import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


def _tenant_fk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"), index=True)


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = (UniqueConstraint("tenant_id", "source", "external_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    source: Mapped[str] = mapped_column(String(32))  # zenoti, csv, ...
    external_id: Mapped[str] = mapped_column(String(64))
    first_name: Mapped[str] = mapped_column(String(100), default="")
    last_name: Mapped[str] = mapped_column(String(100), default="")
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(32))  # E.164
    sms_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    email_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    sms_opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # unsubscribed: no sync may undo it
    # WhatsApp has its own consent: yes, no, or empty when nobody asked. Outside France a clinic can confirm that text
    # consent covers the last case (see actions.whatsapp_block).
    whatsapp_opt_in: Mapped[bool | None] = mapped_column(Boolean)
    whatsapp_opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    gender: Mapped[str | None] = mapped_column(String(1))  # f | m, only when the clinic's file says so. Never sent to the AI

    # Derived by sync (recompute_stats)
    visit_count: Mapped[int] = mapped_column(Integer, default=0)
    last_visit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_appt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ltv: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    main_treatment: Mapped[str | None] = mapped_column(String(120))
    primary_provider: Mapped[str | None] = mapped_column(String(120))
    cadence_days: Mapped[int | None] = mapped_column(Integer)

    # Derived by rules (apply_assessment)
    segment: Mapped[str] = mapped_column(String(16), default="new", index=True)  # new | active | at_risk | dormant
    risk_score: Mapped[int] = mapped_column(Integer, default=0)
    risk_level: Mapped[str | None] = mapped_column(String(16))  # critical | high | watch
    signals: Mapped[list] = mapped_column(JSONB, default=list)
    predicted_lapse_days: Mapped[int | None] = mapped_column(Integer)
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_col()
    anonymised_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # identifiers wiped for good

    @property
    def full_name(self) -> str:
        if self.anonymised_at:
            return "Anonymised patient"
        return f"{self.first_name} {self.last_name}".strip() or "Unknown patient"


class Suppression(Base):
    """Do not contact this patient, whatever their consent says: a flag set by the clinic, or data marked for erasure.
    Opt-outs from a channel stay on the patient (sms_opted_out_at, email_opted_out_at, whatsapp_opted_out_at)."""

    __tablename__ = "suppressions"

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"), index=True)
    reason: Mapped[str] = mapped_column(String(16))  # clinic_flag | erasure
    until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # None: until someone lifts it
    created_by: Mapped[str] = mapped_column(String(320), default="")
    created_at: Mapped[datetime] = created_col()
    lifted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ErasedIdentity(Base):
    """A keyed hash of one identifier of an anonymised patient (see erased.py)."""

    __tablename__ = "erased_identities"
    __table_args__ = (Index("ix_erased_identities_digest", "tenant_id", "digest"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.tenants.id"))
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"))
    kind: Mapped[str] = mapped_column(String(16))  # source_id | name | email | phone
    digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = created_col()


class Appointment(Base):
    __tablename__ = "appointments"
    __table_args__ = (UniqueConstraint("tenant_id", "source", "external_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"), index=True)
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(64))
    service_name: Mapped[str] = mapped_column(String(200), default="")
    service_category: Mapped[str | None] = mapped_column(String(200))  # the export's category, when it has one
    provider_name: Mapped[str | None] = mapped_column(String(120))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    booked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))  # booked | closed | no_show | cancelled | other
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    booking_channel: Mapped[str | None] = mapped_column(String(16))  # whatsapp | telephone | planity | unknown
    booking_channel_by: Mapped[str | None] = mapped_column(String(8))  # file | staff (a file never replaces a staff pick)
    # When the row first reached us. Empty for rows older than this column.
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PatientPackage(Base):
    """Series packages and memberships with remaining sessions and an expiry."""

    __tablename__ = "patient_packages"
    __table_args__ = (UniqueConstraint("tenant_id", "source", "external_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    patient_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"), index=True)
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16))  # package | membership
    name: Mapped[str] = mapped_column(String(200), default="")
    sessions_remaining: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class RiskSnapshot(Base):
    """Daily counts, so the At-risk page can show change since last week."""

    __tablename__ = "risk_snapshots"
    __table_args__ = (UniqueConstraint("tenant_id", "day"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    day: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    critical: Mapped[int] = mapped_column(Integer, default=0)
    high: Mapped[int] = mapped_column(Integer, default=0)
    watch: Mapped[int] = mapped_column(Integer, default=0)
    dormant: Mapped[int] = mapped_column(Integer, default=0)


class Sale(Base):
    """A closed invoice from the platform. Real revenue: LTV and spend use it when present."""

    __tablename__ = "sales"
    __table_args__ = (UniqueConstraint("tenant_id", "source", "external_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    patient_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("retention.patients.id"),
                                                         index=True)  # None for walk-in sales
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(64))
    number: Mapped[str | None] = mapped_column(String(64))
    sold_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    total: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)
    status: Mapped[str] = mapped_column(String(16), default="closed")  # open | closed | refunded | void
    lines: Mapped[list] = mapped_column(JSONB, default=list)  # [{name, item_type, quantity, amount, staff_name}]


class StaffMember(Base):
    __tablename__ = "staff_members"
    __table_args__ = (UniqueConstraint("tenant_id", "source", "external_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(64))
    first_name: Mapped[str] = mapped_column(String(100), default="")
    last_name: Mapped[str] = mapped_column(String(100), default="")
    role: Mapped[str | None] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(320))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class CatalogService(Base):
    """A treatment or service the clinic sells."""

    __tablename__ = "catalog_services"
    __table_args__ = (UniqueConstraint("tenant_id", "source", "external_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200), default="")
    category: Mapped[str | None] = mapped_column(String(120))
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class InventoryItem(Base):
    __tablename__ = "inventory_items"
    __table_args__ = (UniqueConstraint("tenant_id", "source", "external_id"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200), default="")
    category: Mapped[str | None] = mapped_column(String(120))
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OptOut(Base):
    """"Never message this number or address again", per clinic. It belongs to the address, not to one patient
    record, so it covers everyone who shares it and any record added later. Only the person can lift it."""

    __tablename__ = "opt_outs"
    __table_args__ = (
        Index("uq_opt_outs_active", "tenant_id", "channel", "fingerprint", unique=True,
              postgresql_where=text("lifted_at IS NULL")),
        {"schema": "retention"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    channel: Mapped[str] = mapped_column(String(8))  # sms | email | whatsapp
    fingerprint: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = created_col()
    lifted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConsentEvent(Base):
    """Permission history: each time permission was given or taken back. The database refuses changes to it."""

    __tablename__ = "consent_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    tenant_id: Mapped[uuid.UUID] = _tenant_fk()
    # No foreign key: the history stays if the patient record is deleted. Empty for a STOP from an unknown number.
    patient_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    channel: Mapped[str] = mapped_column(String(8))
    granted: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[str] = mapped_column(String(32))  # zenoti, csv, reply, wa_setting, link, provider, staff, staff_confirmed, existing
    actor: Mapped[str] = mapped_column(String(320), default="")  # the signed-in person, when there was one
    created_at: Mapped[datetime] = created_col()
