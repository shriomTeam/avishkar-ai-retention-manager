import uuid
from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy import DateTime, MetaData, create_engine
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.core.config import get_settings

SCHEMA = "retention"

engine = create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=5, max_overflow=5,
                       hide_parameters=True)  # an error must not write a patient's message to the logs
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def created_col() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=now_utc)


def get_db() -> Iterator[Session]:
    """FastAPI dependency. One transaction per request; commit on success."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
