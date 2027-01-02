"""Platform admin: create clinics and their first owner. Not for clinic staff.

After a clinic is in use, the admin cannot touch its users: only the clinic's owners add people (Settings > Team).

Separate sign-in and cookie from the clinic app. Access is a fixed list of Google emails (PLATFORM_ADMIN_EMAILS).
"""

import logging
import uuid
from typing import Literal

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
    admin_emails,
    create_admin_token,
    current_admin,
    current_admin_session,
    end_session,
)
from app.modules import audit, connectors, patients, rules, templates, tenancy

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
    if not claims.get("email_verified") or email not in admin_emails():
        log.warning("platform admin sign-in rejected")
        raise HTTPException(403, "This email is not a platform admin")
    if s.mfa_required:
        return {"mfa": mfa.begin(body.credential, email, "admin")}
    _sign_in(db, response, email)
    return {"ok": True}


@router.post("/auth/mfa")
def login_mfa(body: MfaCode, response: Response, db: Session = Depends(get_db)):
    email = mfa.finish(body.ticket, body.code, "admin")
    if email not in admin_emails():
        raise HTTPException(403, "This email is not a platform admin")
    _sign_in(db, response, email)
    return {"ok": True}


@router.post("/auth/dev-login")
def login_dev(body: DevLogin, response: Response, db: Session = Depends(get_db)):
    """Local development only."""
    if get_settings().auth_mode != "dev":
        raise HTTPException(404)
    if body.email.strip().lower() not in admin_emails():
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
    return {"email": admin}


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


# ---------- Dormant recovery estimate: which one each clinic sees, and how right it was ----------

class RecoveryModelIn(BaseModel):
    model: Literal["legacy", "new"]


@router.get("/recovery-accuracy")
def recovery_accuracy(admin: str = Depends(current_admin), db: Session = Depends(get_db)):
    clinics = sorted(tenancy.list_tenants(db), key=lambda t: t.name.lower())
    names = {str(t.id): t.name for t in clinics}
    rows = rules.accuracy(db)
    return {
        "clinics": [{"id": str(t.id), "name": t.name, "industry": tenancy.industry(t), "shown": rules.shown_model(t)}
                    for t in clinics],
        "summary": rules.accuracy_summary(rows),
        "predictions": [{**r, "clinic": names.get(r["tenant_id"], "")} for r in rows],
    }


@router.post("/clinics/{clinic_id}/recovery-estimate")
def set_recovery_estimate(clinic_id: uuid.UUID, body: RecoveryModelIn, admin: str = Depends(current_admin),
                          db: Session = Depends(get_db)):
    try:
        t = tenancy.get_tenant(db, clinic_id)
    except LookupError:
        raise HTTPException(404, "Clinic not found") from None
    if rules.set_shown_model(db, t, body.model):
        audit.record(db, t.id, "settings_changed", f"Platform admin set the Dormant estimate to {body.model}",
                     actor_type="user", actor_id=f"platform admin {admin}", meta={"fields": ["recovery_estimate"]})
    return {"id": str(t.id), "shown": rules.shown_model(t)}
