"""Sign-in sessions. The cookie only names a session: the database decides if it is still alive.

A session ends on logout, after `session_idle_minutes` with no input from the person, after its maximum life, or
when the user is removed. Pages that refresh by themselves do not count as input (see `touch`).
"""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import DateTime, ForeignKey, String, delete, or_, update
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.config import get_settings
from app.core.db import Base, created_col, now_utc, uuid_pk

TOUCH_SECONDS = 30  # write `last_seen_at` at most this often


class LoginSession(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = uuid_pk()
    # One of the two: a clinic user, or a platform admin (who has no user row).
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("retention.users.id", ondelete="CASCADE"), index=True)
    admin_email: Mapped[str | None] = mapped_column(String(320), index=True)
    # Set only on a support session: the clinic a platform admin opened. Their /admin session leaves it empty.
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("retention.tenants.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = created_col()
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def start(db: Session, *, hours: int, user_id: uuid.UUID | None = None, admin_email: str | None = None,
          tenant_id: uuid.UUID | None = None) -> LoginSession:
    now = now_utc()
    mine = LoginSession.user_id == user_id if user_id else LoginSession.admin_email == admin_email
    # Tidy up this person's dead sessions while we are here.
    db.execute(delete(LoginSession).where(mine, or_(LoginSession.expires_at < now, LoginSession.revoked_at.is_not(None))))
    s = LoginSession(user_id=user_id, admin_email=admin_email, tenant_id=tenant_id, created_at=now, last_seen_at=now,
                     expires_at=now + timedelta(hours=hours))
    db.add(s)
    db.flush()
    return s


def find_alive(db: Session, session_id: uuid.UUID) -> LoginSession | None:
    s = db.get(LoginSession, session_id, populate_existing=True)
    now = now_utc()
    if s is None or s.revoked_at is not None or s.expires_at <= now:
        return None
    if s.last_seen_at <= now - timedelta(minutes=get_settings().session_idle_minutes):
        return None
    return s


def touch(db: Session, session_id: uuid.UUID) -> None:
    """The person did something on screen."""
    now = now_utc()
    db.execute(update(LoginSession).where(
        LoginSession.id == session_id, LoginSession.last_seen_at < now - timedelta(seconds=TOUCH_SECONDS),
    ).values(last_seen_at=now))


def revoke(db: Session, session_id: uuid.UUID) -> None:
    db.execute(update(LoginSession).where(LoginSession.id == session_id, LoginSession.revoked_at.is_(None))
               .values(revoked_at=now_utc()))
