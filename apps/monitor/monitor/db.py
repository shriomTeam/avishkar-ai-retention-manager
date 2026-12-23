"""The monitor's own tables, in their own schema of the app's database."""

from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    Identity,
    Index,
    Integer,
    MetaData,
    String,
    create_engine,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from monitor.config import get_settings

SCHEMA = "monitor"

# A small pool: a burst of events must never take the connections the app needs.
engine = create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=3, max_overflow=2,
                       pool_timeout=10, connect_args={"connect_timeout": 5})
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)


class Event(Base):
    """One thing the app reported. The id is the log entry's id, so a repeated delivery is ignored."""

    __tablename__ = "events"
    __table_args__ = (Index("ix_events_name_ts", "name", "ts"),)

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    name: Mapped[str] = mapped_column(String(48))
    severity: Mapped[str] = mapped_column(String(10))
    service: Mapped[str] = mapped_column(String(64))
    tenant_id: Mapped[str | None] = mapped_column(String(36))
    ref: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    channel: Mapped[str | None] = mapped_column(String(16))
    job: Mapped[str | None] = mapped_column(String(32))
    ok: Mapped[bool | None] = mapped_column()


class Sample(Base):
    """One number at one time: health (1 or 0), response time, queue depth, late messages."""

    __tablename__ = "samples"
    __table_args__ = (Index("ix_samples_name_ts", "name", "ts"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    name: Mapped[str] = mapped_column(String(96))
    value: Mapped[float] = mapped_column(Float)


class Alert(Base):
    """A problem from start to end. Only one open alert per rule and scope (a clinic, a job, or nothing)."""

    __tablename__ = "alerts"
    __table_args__ = (
        Index("uq_alerts_open", "rule_key", "scope", unique=True, postgresql_where=text("resolved_at is null")),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    rule_key: Mapped[str] = mapped_column(String(48))
    scope: Mapped[str] = mapped_column(String(64), default="")
    scope_label: Mapped[str] = mapped_column(String(200), default="")
    severity: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str] = mapped_column(String(300))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Channels already told, so a retry never sends the same message twice.
    open_sent: Mapped[list] = mapped_column(JSONB, default=list)
    resolve_sent: Mapped[list] = mapped_column(JSONB, default=list)
    open_done: Mapped[bool] = mapped_column(default=False)
    resolve_done: Mapped[bool] = mapped_column(default=False)
    notify_error: Mapped[str | None] = mapped_column(String(200))


class Recipient(Base):
    """Who gets alert email, as added on the Alerts page. Addresses from ALERT_EMAILS are not stored here."""

    __tablename__ = "recipients"

    email: Mapped[str] = mapped_column(String(254), primary_key=True)
    added_by: Mapped[str] = mapped_column(String(320))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RuleSetting(Base):
    """What staff can change on an alert rule. The rule itself is code (rules.py)."""

    __tablename__ = "rule_settings"

    key: Mapped[str] = mapped_column(String(48), primary_key=True)
    threshold: Mapped[int] = mapped_column(Integer)
    window_minutes: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(default=True)
    slack: Mapped[bool] = mapped_column(default=True)
    email: Mapped[bool] = mapped_column(default=False)
    updated_by: Mapped[str | None] = mapped_column(String(320))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def init_db() -> None:
    """Create the schema and tables. Safe when two instances start at once."""
    with engine.begin() as conn:
        conn.execute(text("select pg_advisory_xact_lock(hashtext('monitor-init'))"))
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        Base.metadata.create_all(conn)
