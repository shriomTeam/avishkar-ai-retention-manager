"""Platform admin: create clinics and their first owner. Not for clinic staff.

After a clinic is in use, the admin cannot touch its users: only the clinic's owners add people (Settings > Team).
An Avishkar person can still work inside a clinic, by opening it from here: that makes no user row, so it never
shows in the clinic's team. See "Avishkar access" below and in the README.

Separate sign-in and cookie from the clinic app. Access is a fixed list of Google emails (PLATFORM_ADMIN_EMAILS).
"""

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from google.auth.transport import requests as g_requests
from google.oauth2 import id_token
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import mfa, sessions
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import (
    ADMIN_COOKIE_NAME,
    COOKIE_NAME,
    admin_emails,
    allowed_admin_emails,
    create_admin_token,
    create_support_token,
    current_admin,
    current_admin_session,
    end_session,
    is_root_admin,
)
from app.modules import audit, connectors, patients, templates, tenancy
from app.modules.admin import service

router = APIRouter(prefix="/admin", tags=["admin"])
log = logging.getLogger(__name__)


class GoogleLogin(BaseModel):
    credential: str


class DevLogin(BaseModel):
    email: str


class MfaCode(BaseModel):
    ticket: str = Field(max_length=8000)
    code: str = Field(min_length=6, max_length=10)


class ClinicIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    location: str = Field(default="", max_length=200)
    timezone: str = Field(default_factory=tenancy.default_timezone)
    sms_from_number: str | None = None
    owner_email: EmailStr
    owner_name: str = Field(default="", max_length=200)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        return tenancy.check_region_timezone(tenancy.validate_timezone(v))

    @field_validator("sms_from_number")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return tenancy.normalize_sms_sender(v)


class OwnerEmailIn(BaseModel):
    email: EmailStr


def _sign_in(db: Session, response: Response, email: str) -> None:
    s = get_settings()
    log.info("platform admin signed in")  # no email in logs
    response.set_cookie(ADMIN_COOKIE_NAME, create_admin_token(db, email), httponly=True, secure=s.cookie_secure,
                        samesite="lax", max_age=s.admin_session_hours * 3600, path="/")


@router.post("/auth/google")
def login_google(body: GoogleLogin, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    if s.auth_mode != "google" or not s.google_client_id:
        raise HTTPException(400, "Google login is not configured")
    try:
        claims = id_token.verify_oauth2_token(body.credential, g_requests.Request(), s.google_client_id)
    except ValueError:
        raise HTTPException(401, "Google token is not valid") from None
    email = str(claims.get("email", "")).lower()
    if not claims.get("email_verified") or email not in allowed_admin_emails(db):
        log.warning("platform admin sign-in rejected")
        raise HTTPException(403, "This email is not a platform admin")
    if s.mfa_required:
        return {"mfa": mfa.begin(body.credential, email, "admin")}
    _sign_in(db, response, email)
    return {"ok": True}


@router.post("/auth/mfa")
def login_mfa(body: MfaCode, response: Response, db: Session = Depends(get_db)):
    email = mfa.finish(body.ticket, body.code, "admin")
    if email not in allowed_admin_emails(db):
        raise HTTPException(403, "This email is not a platform admin")
    _sign_in(db, response, email)
    return {"ok": True}


@router.post("/auth/dev-login")
def login_dev(body: DevLogin, response: Response, db: Session = Depends(get_db)):
    """Local development only."""
    if get_settings().auth_mode != "dev":
        raise HTTPException(404)
    if body.email.strip().lower() not in allowed_admin_emails(db):
        raise HTTPException(403, "This email is not a platform admin")
    _sign_in(db, response, body.email.strip().lower())
    return {"ok": True}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    end_session(db, request.cookies.get(ADMIN_COOKIE_NAME))
    response.delete_cookie(ADMIN_COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/auth/activity")
def activity(session: sessions.LoginSession = Depends(current_admin_session), db: Session = Depends(get_db)):
    sessions.touch(db, session.id)
    return {"ok": True}


@router.get("/me")
def me(admin: str = Depends(current_admin)):
    # `root` may change who has platform access; someone added in the screen may only use it.
    return {"email": admin, "root": is_root_admin(admin)}


def require_root_admin(admin: str = Depends(current_admin)) -> str:
    """Platform access, and the record of how it was used, stay with the deploy's own list: nobody added in the
    screen can widen their own reach, or quietly review the colleagues who could see them."""
    if not is_root_admin(admin):
        raise HTTPException(403, "Only an admin on the deploy's own list can do this")
    return admin


def _in_use(db: Session, tenant_id: uuid.UUID) -> bool:
    """Someone has signed in, or there is patient data. From then on the admin cannot change who gets in."""
    return audit.has_event(db, tenant_id, "login") or patients.segment_counts(db, tenant_id)["total"] > 0


def _clinic_row(db: Session, t) -> dict:
    users = tenancy.list_users(db, t.id)
    conns = connectors.active_connections(db, t.id)
    return {
        "id": str(t.id), "name": t.name, "location": t.location, "timezone": t.timezone,
        "sms_from_number": t.sms_from_number, "created_at": t.created_at.isoformat(),
        "users": [{"id": str(u.id), "email": u.email, "name": u.name, "role": u.role} for u in users],
        "patients": patients.segment_counts(db, t.id)["total"],
        "in_use": _in_use(db, t.id),
        "platform_access_enabled": t.platform_access_enabled,
        "messages": templates.totals(db, t),
        "connections": [{"provider": c.provider, "center": c.center_name, **connectors.sync_state(c)} for c in conns],
    }


@router.get("/clinics")
def list_clinics(admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    return [_clinic_row(db, t) for t in sorted(tenancy.list_tenants(db), key=lambda t: t.created_at, reverse=True)]


@router.post("/clinics", status_code=201)
def create_clinic(body: ClinicIn, admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    try:
        with db.begin_nested():  # one transaction: a clash on the SMS number or email leaves nothing behind
            t = tenancy.create_tenant_with_owner(db, body.name.strip(), body.location.strip(),
                                                 str(body.owner_email), body.owner_name.strip())
            t.timezone = body.timezone
            t.sms_from_number = body.sms_from_number
            db.flush()
    except ValueError as exc:  # owner email already belongs to a clinic
        raise HTTPException(409, str(exc)) from None
    except IntegrityError:
        raise HTTPException(409, "This SMS number is already used by another clinic") from None
    audit.record(db, t.id, "clinic_created", f"Clinic created by platform admin. Owner: {body.owner_email}",
                 actor_type="user", actor_id=f"platform admin {admin}")
    return _clinic_row(db, t)


@router.post("/clinics/{clinic_id}/owner-email")
def correct_owner_email(clinic_id: uuid.UUID, body: OwnerEmailIn, admin: str = Depends(current_admin),
                        db: Session = Depends(get_db)):
    """For a typing error at onboarding. Refused once the clinic is in use: it would let the admin take the account."""
    try:
        t = tenancy.get_tenant(db, clinic_id)
    except LookupError:
        raise HTTPException(404, "Clinic not found") from None
    users = tenancy.lock_users(db, t.id)  # before the check, so nobody can sign in between it and the change
    if _in_use(db, t.id):
        raise HTTPException(409, "This clinic is in use. Only its owners can change the team now")
    owner = next((u for u in users if u.role == "owner"), None)
    if owner is None:
        raise HTTPException(404, "This clinic has no owner")
    old, new = owner.email, str(body.email).lower().strip()
    if new != old:
        try:
            with db.begin_nested():
                tenancy.set_user_email(db, owner, new)
        except (ValueError, IntegrityError):
            raise HTTPException(409, "This email already belongs to a clinic") from None
        audit.record(db, t.id, "owner_email_corrected", f"Platform admin changed the owner email from {old} to {new}",
                     actor_type="user", actor_id=f"platform admin {admin}")
    return _clinic_row(db, t)


# ---------- platform access: who the Avishkar people are, and which clinics they may open ----------


class StaffIn(BaseModel):
    email: EmailStr
    name: str = Field(default="", max_length=200)


class EnabledIn(BaseModel):
    enabled: bool


def _staff_out(s) -> dict:
    return {"id": str(s.id), "email": s.email, "name": s.name, "enabled": s.enabled,
            "created_at": s.created_at.isoformat(), "created_by": s.created_by,
            "from_deploy": False}


def _staff_list(db: Session) -> list[dict]:
    """The people added here, and the deploy's own list shown alongside them so the whole picture is in one place."""
    added = [_staff_out(s) for s in service.list_staff(db)]
    known = {s["email"] for s in added}
    fixed = [{"id": None, "email": e, "name": "", "enabled": True, "created_at": None, "created_by": "",
              "from_deploy": True} for e in sorted(admin_emails()) if e not in known]
    return fixed + added


@router.get("/staff")
def list_staff(admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    return {"staff": _staff_list(db), "can_edit": is_root_admin(admin)}


@router.post("/staff", status_code=201)
def add_staff(body: StaffIn, admin: str = Depends(require_root_admin), db: Session = Depends(get_db)):
    try:
        service.add_staff(db, str(body.email), body.name, admin)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    log.info("platform staff added")  # no email in logs
    return {"staff": _staff_list(db), "can_edit": True}


@router.patch("/staff/{staff_id}")
def set_staff_enabled(staff_id: uuid.UUID, body: EnabledIn, admin: str = Depends(require_root_admin),
                      db: Session = Depends(get_db)):
    s = service.get_staff(db, staff_id)
    if s is None:
        raise HTTPException(404, "Not found")
    service.set_enabled(db, s, body.enabled)  # their next request decides it: no live session survives an "off"
    return {"staff": _staff_list(db), "can_edit": True}


@router.delete("/staff/{staff_id}")
def remove_staff(staff_id: uuid.UUID, admin: str = Depends(require_root_admin), db: Session = Depends(get_db)):
    s = service.get_staff(db, staff_id)
    if s is None:
        raise HTTPException(404, "Not found")
    service.remove_staff(db, s)
    return {"staff": _staff_list(db), "can_edit": True}


def _clinic(db: Session, clinic_id: uuid.UUID):
    try:
        return tenancy.get_tenant(db, clinic_id)
    except LookupError:
        raise HTTPException(404, "Clinic not found") from None


@router.post("/clinics/{clinic_id}/platform-access")
def set_platform_access(clinic_id: uuid.UUID, body: EnabledIn, admin: str = Depends(require_root_admin),
                        db: Session = Depends(get_db)):
    """The clinic's switch. Off: every Avishkar person is out of it on their next request."""
    t = _clinic(db, clinic_id)
    if t.platform_access_enabled != body.enabled:
        t.platform_access_enabled = body.enabled
        db.flush()
        word = "on" if body.enabled else "off"
        audit.record(db, t.id, "platform_access_changed", f"Avishkar access switched {word} by {admin}",
                     actor_type="user", actor_id=f"platform admin {admin}")
    return _clinic_row(db, t)


@router.post("/clinics/{clinic_id}/open")
def open_clinic(clinic_id: uuid.UUID, response: Response, admin: str = Depends(current_admin),
                db: Session = Depends(get_db)):
    """Start a clinic session for an Avishkar person.

    They get no user row, so they never appear in the clinic's Team screen. The clinic's audit log says they
    were here, and every request they make re-checks the staff list and this clinic's switch.
    """
    t = _clinic(db, clinic_id)
    if not t.platform_access_enabled:
        raise HTTPException(403, "Platform access is switched off for this clinic")
    s = get_settings()
    response.set_cookie(COOKIE_NAME, create_support_token(db, admin, t.id), httponly=True,
                        secure=s.cookie_secure, samesite="lax", max_age=s.admin_session_hours * 3600, path="/")
    audit.record(db, t.id, "platform_access_opened", f"Avishkar support opened this clinic ({admin})",
                 actor_type="user", actor_id=f"platform admin {admin}")
    audit.record_access_open(db, admin, t.id, t.name)  # and in Avishkar's own record, which spans clinics
    log.info("platform admin opened a clinic")
    return {"ok": True}


@router.get("/access-log")
def access_log(email: str | None = None, clinic: uuid.UUID | None = None, patients_only: bool = False,
               admin: str = Depends(require_root_admin), db: Session = Depends(get_db)):
    """Avishkar's own record of what our people reached inside clinics, reads included.

    Kept to the deploy's own list: it is the oversight surface, and it names which patient records were opened.
    Rows hold patient ids, never names, the same way the clinic's audit log does.
    """
    rows = audit.access_log(db, email=email, tenant_id=clinic, patients_only=patients_only,
                            actor_kind="platform")  # the clinic's own staff are reviewed by the clinic
    return {
        "entries": [{
            "id": str(r.id), "at": r.at.isoformat(), "email": r.email, "clinic": r.clinic_name,
            "clinic_id": str(r.tenant_id), "kind": r.kind, "method": r.method, "route": r.route, "path": r.path,
            "patient_id": str(r.patient_id) if r.patient_id else None,
        } for r in rows],
        "people": sorted({s["email"] for s in _staff_list(db)}),
    }
