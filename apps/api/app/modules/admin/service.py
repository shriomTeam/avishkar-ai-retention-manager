"""The Avishkar people who may sign in to /admin and open a clinic.

Kept apart from `users` on purpose: a clinic's Team screen lists that clinic's own users, so nobody here can
appear in it. Switching someone off, or switching a clinic off, takes effect on their next request.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.admin.models import PlatformStaff

MAX_STAFF = 50


def list_staff(db: Session) -> list[PlatformStaff]:
    return list(db.scalars(select(PlatformStaff).order_by(PlatformStaff.created_at)))


def get_staff(db: Session, staff_id: uuid.UUID) -> PlatformStaff | None:
    return db.get(PlatformStaff, staff_id)


def get_by_email(db: Session, email: str) -> PlatformStaff | None:
    return db.scalars(select(PlatformStaff).where(PlatformStaff.email == email.strip().lower())).first()


def add_staff(db: Session, email: str, name: str, created_by: str) -> PlatformStaff:
    email = email.strip().lower()
    if get_by_email(db, email) is not None:
        raise ValueError("This email is already on the list")
    if len(list_staff(db)) >= MAX_STAFF:
        raise ValueError(f"A maximum of {MAX_STAFF} people can have platform access")
    s = PlatformStaff(email=email, name=name.strip(), created_by=created_by.strip().lower())
    db.add(s)
    db.flush()
    return s


def set_enabled(db: Session, staff: PlatformStaff, enabled: bool) -> PlatformStaff:
    staff.enabled = enabled
    db.flush()
    return staff


def remove_staff(db: Session, staff: PlatformStaff) -> None:
    db.delete(staff)
    db.flush()
