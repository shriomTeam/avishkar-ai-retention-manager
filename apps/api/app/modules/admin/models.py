import uuid
from datetime import datetime

from sqlalchemy import Boolean, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, created_col, uuid_pk


class PlatformStaff(Base):
    """An Avishkar person who may sign in to /admin and open a clinic.

    Deliberately not a row in `users`: a clinic's Team screen lists its own users, so platform people cannot
    show up there. What they do inside a clinic is written to that clinic's audit log instead.
    """

    __tablename__ = "platform_staff"
    __table_args__ = (UniqueConstraint("email", name="uq_platform_staff_email"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(320))
    name: Mapped[str] = mapped_column(String(200), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)  # off: keeps the row, ends the access
    created_at: Mapped[datetime] = created_col()
    created_by: Mapped[str] = mapped_column(String(320), default="")
