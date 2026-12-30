"""Session cookie (JWT), principal dependency, secret encryption."""

import uuid
from dataclasses import dataclass
from datetime import datetime

import jwt
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import sessions
from app.core.config import get_settings
from app.core.db import get_db
from app.core.permissions import effective

COOKIE_NAME = "retention_session"
ADMIN_COOKIE_NAME = "retention_admin"


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str  # owner | staff (front desk) | custom
    email: str
    permissions: frozenset[str] | None = None  # None: what the built-in role gives
    session_id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        if self.permissions is None:
            object.__setattr__(self, "permissions", effective(self.role, None))

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def _sign(claims: dict, expires_at: datetime) -> str:
    return jwt.encode({**claims, "exp": expires_at}, get_settings().session_secret, algorithm="HS256")


def create_session_token(db: Session, user_id: uuid.UUID) -> str:
    s = sessions.start(db, user_id=user_id, hours=get_settings().session_hours)
    return _sign({"sub": str(user_id), "sid": str(s.id)}, s.expires_at)


def read_token(token: str | None) -> dict:
    """The claims of a cookie we signed, with `sid` as a UUID. Anything else is a 401."""
    if not token:
        raise HTTPException(401, "Not signed in")
    try:
        data = jwt.decode(token, get_settings().session_secret, algorithms=["HS256"])
        data["sid"] = uuid.UUID(data["sid"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        raise HTTPException(401, "Session is not valid") from None
    return data


def current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    """Read the session cookie, then check the session and the user in the database.

    The database check makes "log out", "remove user" and "change role" work at once.
    """
    data = read_token(request.cookies.get(COOKIE_NAME))
    session = sessions.find_alive(db, data["sid"])
    if session is None or session.user_id is None:
        raise HTTPException(401, "Session is not valid")
    user_id = session.user_id
    row = db.execute(text(
        "select u.tenant_id, u.role, u.email, r.permissions from retention.users u "
        "left join retention.roles r on r.id = u.custom_role_id and r.tenant_id = u.tenant_id where u.id = :i"
    ), {"i": user_id}).first()
    if row is None:
        raise HTTPException(401, "Session is not valid")
    db.info["actor"] = row.email  # who to name in permission history
    return Principal(user_id, row.tenant_id, row.role, row.email, effective(row.role, row.permissions), session.id)


def require(permission: str):
    """Route guard: a signed-in user who has `permission`. tests/test_permissions.py fails on a route with no guard."""

    def guard(p: Principal = Depends(current_principal)) -> Principal:
        if not p.can(permission):
            raise HTTPException(403, "Your role does not allow this")
        return p

    guard.permission = permission
    return guard


def admin_emails() -> set[str]:
    return {e.strip().lower() for e in get_settings().platform_admin_emails.split(",") if e.strip()}


def create_admin_token(db: Session, email: str) -> str:
    s = sessions.start(db, admin_email=email.lower(), hours=get_settings().admin_session_hours)
    return _sign({"sub": email.lower(), "adm": True, "sid": str(s.id)}, s.expires_at)


def current_admin_session(request: Request, db: Session = Depends(get_db)) -> sessions.LoginSession:
    """Platform admin session. The allowed-email list is checked on every request, so removing an email revokes access."""
    data = read_token(request.cookies.get(ADMIN_COOKIE_NAME))
    session = sessions.find_alive(db, data["sid"])
    if session is None or not data.get("adm") or session.admin_email not in admin_emails():
        raise HTTPException(401, "Session is not valid")
    return session


def current_admin(session: sessions.LoginSession = Depends(current_admin_session)) -> str:
    return session.admin_email


def end_session(db: Session, token: str | None) -> uuid.UUID | None:
    """Log out: the session dies on the server, so a copy of the cookie is useless. Returns its user, if it had one."""
    try:
        session = sessions.find_alive(db, read_token(token)["sid"])
    except HTTPException:
        return None
    if session is None:
        return None
    sessions.revoke(db, session.id)
    return session.user_id


def check_origin(request: Request) -> None:
    """CSRF guard for cookie auth: state-changing calls must come from our own web origin."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origin = request.headers.get("origin")
    allowed = {o.strip() for o in get_settings().allowed_origin.split(",")}
    if origin and origin not in allowed:
        raise HTTPException(403, "Origin not allowed")


def _fernet() -> Fernet:
    return Fernet(get_settings().secrets_key.encode())


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()
