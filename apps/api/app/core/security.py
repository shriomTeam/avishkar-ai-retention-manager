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
from app.core.permissions import TOUCHES_PATIENTS, effective

COOKIE_NAME = "retention_session"
ADMIN_COOKIE_NAME = "retention_admin"


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID | None  # None on a support session: an Avishkar person has no user row in the clinic
    tenant_id: uuid.UUID
    role: str  # owner | staff (front desk) | custom | platform
    email: str
    permissions: frozenset[str] | None = None  # None: what the built-in role gives
    session_id: uuid.UUID | None = None
    platform: bool = False  # an Avishkar person who opened this clinic from /admin

    def __post_init__(self) -> None:
        if self.permissions is None:
            object.__setattr__(self, "permissions", effective(self.role, None))

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    @property
    def actor_type(self) -> str:
        return "user"  # the log shows who by `actor_id`; platform access says so there

    @property
    def actor_id(self) -> str:
        """Who to name in the clinic's audit log."""
        return f"platform admin {self.email}" if self.platform else str(self.user_id)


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
    if session is None:
        raise HTTPException(401, "Session is not valid")
    if session.user_id is None:
        return _support_principal(db, session, request)
    user_id = session.user_id
    row = db.execute(text(
        "select u.tenant_id, u.role, u.email, r.permissions from retention.users u "
        "left join retention.roles r on r.id = u.custom_role_id and r.tenant_id = u.tenant_id where u.id = :i"
    ), {"i": user_id}).first()
    if row is None:
        raise HTTPException(401, "Session is not valid")
    db.info["actor"] = row.email  # who to name in permission history
    return Principal(user_id, row.tenant_id, row.role, row.email, effective(row.role, row.permissions), session.id)


# Housekeeping the app polls by itself. Logging these would bury the access log in noise and shows nothing.
REPEAT_WINDOW = 300  # seconds; a read of the same record again inside this adds no row

NOT_ACCESS = {"/api/auth/activity", "/api/me", "/api/version", "/api/auth/config", "/healthz", "/health"}


def _support_principal(db: Session, session: "sessions.LoginSession", request: Request) -> Principal:
    """An Avishkar person who opened this clinic from /admin.

    Checked again on every request, so taking someone off the staff list, or switching the clinic off, ends
    their access at once — the same way removing a clinic user does.
    """
    email, tenant_id = (session.admin_email or "").lower(), session.tenant_id
    if not email or tenant_id is None:
        raise HTTPException(401, "Session is not valid")
    clinic = db.execute(text("select platform_access_enabled, name from retention.tenants where id = :i"),
                        {"i": tenant_id}).first()
    if clinic is None or not clinic.platform_access_enabled or email not in allowed_admin_emails(db):
        raise HTTPException(401, "Session is not valid")
    db.info["actor"] = f"platform admin {email}"  # who to name in permission history
    # Every audit entry this request writes names them as Avishkar, not as a bare email (audit.record reads this).
    db.info["platform_actor"] = email
    # Avishkar is recorded for every request, not only the patient ones: what our people reach is the question.
    _record_access(db, request, tenant_id=tenant_id, email=email, actor_kind="platform",
                   session_id=session.id, clinic_name=clinic.name)
    return Principal(None, tenant_id, "platform", email, effective("platform", None), session.id, platform=True)


def _record_access(db: Session, request: Request, *, tenant_id: uuid.UUID, email: str, actor_kind: str,
                   user_id: uuid.UUID | None = None, session_id: uuid.UUID | None = None,
                   clinic_name: str = "") -> None:
    """Who looked at what. The audit log holds changes; this holds reads as well, which is what a review asks for.

    Written in the same transaction as the request, so it records what actually happened: a request that fails
    rolls this row back with the work it did not do.
    """
    route = getattr(request.scope.get("route"), "path", "") or ""
    if route in NOT_ACCESS:
        return
    raw = request.path_params.get("patient_id")
    try:
        patient_id = uuid.UUID(str(raw)) if raw else None
    except (ValueError, AttributeError):
        patient_id = None
    # A page that reloads itself is not a new act of looking, and Today polls every 3 seconds while a draft is
    # being written. So a read repeated on the same record within the window adds nothing: the row already there
    # says this person was in it. A change is always written, because each one is its own act.
    db.execute(text(
        "insert into retention.access_log "
        "(id, at, tenant_id, clinic_name, actor_kind, email, user_id, kind, method, route, path, patient_id, session_id) "
        "select cast(:id as uuid), now(), cast(:tenant_id as uuid), cast(:clinic_name as varchar), "
        "cast(:actor_kind as varchar), cast(:email as varchar), cast(:user_id as uuid), cast(:kind as varchar), "
        "cast(:method as varchar), cast(:route as varchar), cast(:path as varchar), cast(:patient_id as uuid), "
        "cast(:sid as uuid) "
        "where :kind = 'change' or not exists ("
        "  select 1 from retention.access_log"
        "  where email = :email and tenant_id = cast(:tenant_id as uuid) and route = :route"
        "    and patient_id is not distinct from cast(:patient_id as uuid)"
        "    and at > now() - make_interval(secs => :window))"
    ), {
        "id": uuid.uuid4(), "tenant_id": tenant_id, "clinic_name": (clinic_name or "")[:200],
        "actor_kind": actor_kind, "email": email, "user_id": user_id,
        "kind": "read" if request.method in ("GET", "HEAD", "OPTIONS") else "change",
        "method": request.method[:8], "route": route[:200], "path": str(request.url.path)[:300],
        "patient_id": patient_id, "sid": session_id, "window": REPEAT_WINDOW,
    })


def require(permission: str):
    """Route guard: a signed-in user who has `permission`. tests/test_permissions.py fails on a route with no guard."""

    def guard(request: Request, p: Principal = Depends(current_principal),
              db: Session = Depends(get_db)) -> Principal:
        if not p.can(permission):
            raise HTTPException(403, "Your role does not allow this")
        # The clinic's own people are recorded here, where the permission says the route reaches patient data.
        # An Avishkar person is already recorded for every request they make, so they are not recorded twice.
        if not p.platform and permission in TOUCHES_PATIENTS:
            _record_access(db, request, tenant_id=p.tenant_id, email=p.email, actor_kind="staff",
                           user_id=p.user_id, session_id=p.session_id)
        return p

    guard.permission = permission
    return guard


def admin_emails() -> set[str]:
    """The deploy's own list (PLATFORM_ADMIN_EMAILS). These are the only ones who may change platform access."""
    return {e.strip().lower() for e in get_settings().platform_admin_emails.split(",") if e.strip()}


def is_root_admin(email: str) -> bool:
    """Someone added in the admin screen cannot widen access: only the deploy's list changes who has it."""
    return email.strip().lower() in admin_emails()


def staff_emails(db: Session) -> set[str]:
    rows = db.execute(text("select lower(email) as email from retention.platform_staff where enabled")).all()
    return {r.email for r in rows}


def allowed_admin_emails(db: Session) -> set[str]:
    """Who may sign in to /admin: the deploy's list, plus the Avishkar people added in the admin screen."""
    return admin_emails() | staff_emails(db)


def create_support_token(db: Session, email: str, tenant_id: uuid.UUID) -> str:
    """A clinic-app session for an Avishkar person. No `adm` claim, so it is no use on the admin screens."""
    s = sessions.start(db, admin_email=email.lower(), tenant_id=tenant_id,
                       hours=get_settings().admin_session_hours)
    return _sign({"sub": email.lower(), "sid": str(s.id)}, s.expires_at)


def create_admin_token(db: Session, email: str) -> str:
    s = sessions.start(db, admin_email=email.lower(), hours=get_settings().admin_session_hours)
    return _sign({"sub": email.lower(), "adm": True, "sid": str(s.id)}, s.expires_at)


def current_admin_session(request: Request, db: Session = Depends(get_db)) -> sessions.LoginSession:
    """Platform admin session. The allowed-email list is checked on every request, so removing an email revokes access."""
    data = read_token(request.cookies.get(ADMIN_COOKIE_NAME))
    session = sessions.find_alive(db, data["sid"])
    if session is None or not data.get("adm") or session.admin_email not in allowed_admin_emails(db):
        raise HTTPException(401, "Session is not valid")
    return session


def current_admin(session: sessions.LoginSession = Depends(current_admin_session)) -> str:
    return session.admin_email


def read_session(db: Session, token: str | None) -> sessions.LoginSession | None:
    """The live session a cookie names, or None. Never raises: used where a bad cookie is not an error."""
    try:
        return sessions.find_alive(db, read_token(token)["sid"])
    except HTTPException:
        return None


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
