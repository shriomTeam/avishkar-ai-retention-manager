"""Session cookie (JWT), principal dependency, secret encryption."""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db

COOKIE_NAME = "retention_session"
ADMIN_COOKIE_NAME = "retention_admin"


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    role: str  # owner | staff
    email: str

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"


def create_session_token(user_id: uuid.UUID, tenant_id: uuid.UUID, role: str, email: str) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "role": role,
        "email": email,
        "iat": now,
        "exp": now + timedelta(hours=s.session_hours),
    }
    return jwt.encode(payload, s.session_secret, algorithm="HS256")


def current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    """Read the session cookie, then check the user in the database.

    The database check makes "remove user" and "change role" work at once, not after the cookie expires.
    """
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(401, "Not signed in")
    try:
        data = jwt.decode(token, get_settings().session_secret, algorithms=["HS256"])
        user_id = uuid.UUID(data["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(401, "Session is not valid") from None
    row = db.execute(text("select tenant_id, role, email from retention.users where id = :i"), {"i": user_id}).first()
    if row is None:
        raise HTTPException(401, "Session is not valid")
    return Principal(user_id, row.tenant_id, row.role, row.email)


def require_owner(p: Principal = Depends(current_principal)) -> Principal:
    if not p.is_owner:
        raise HTTPException(403, "Owner role required")
    return p


def admin_emails() -> set[str]:
    return {e.strip().lower() for e in get_settings().platform_admin_emails.split(",") if e.strip()}


def create_admin_token(email: str) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {"sub": email.lower(), "adm": True, "iat": now, "exp": now + timedelta(hours=s.admin_session_hours)}
    return jwt.encode(payload, s.session_secret, algorithm="HS256")


def current_admin(request: Request) -> str:
    """Platform admin session. The allowed-email list is checked on every request, so removing an email revokes access."""
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if not token:
        raise HTTPException(401, "Not signed in")
    try:
        data = jwt.decode(token, get_settings().session_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Session is not valid") from None
    email = str(data.get("sub", "")).lower()
    if not data.get("adm") or email not in admin_emails():
        raise HTTPException(401, "Session is not valid")
    return email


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
