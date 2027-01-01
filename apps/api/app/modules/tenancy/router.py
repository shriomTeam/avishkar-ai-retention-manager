import logging
import uuid
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from google.auth.transport import requests as g_requests
from google.oauth2 import id_token
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import mfa, sessions
from app.core import permissions as perm
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import (
    COOKIE_NAME,
    Principal,
    create_session_token,
    current_principal,
    end_session,
    read_session,
    require,
)
from app.modules import audit, reports
from app.modules.tenancy import service

router = APIRouter(tags=["auth"])
log = logging.getLogger(__name__)


class GoogleLogin(BaseModel):
    credential: str  # Google ID token from Google Identity Services


class MfaCode(BaseModel):
    ticket: str = Field(max_length=8000)
    code: str = Field(min_length=6, max_length=10)


class DevLogin(BaseModel):
    email: str  # dev only: allows seed addresses such as owner@radiance.test


class NewUser(BaseModel):
    email: EmailStr
    name: str = ""
    role: str = "staff"  # owner | staff | custom
    role_id: uuid.UUID | None = None  # with role "custom"


def _set_cookie(db: Session, response: Response, user) -> None:
    s = get_settings()
    token = create_session_token(db, user.id)
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, secure=s.cookie_secure, samesite="lax",
        max_age=s.session_hours * 3600, path="/",
    )


def _signed_in(db: Session, response: Response, user) -> None:
    _set_cookie(db, response, user)
    audit.record(db, user.tenant_id, "login", f"{user.email} signed in", actor_type="user", actor_id=str(user.id))


@router.post("/auth/google")
def login_google(body: GoogleLogin, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    if s.auth_mode != "google" or not s.google_client_id:
        raise HTTPException(400, "Google login is not configured")
    try:
        claims = id_token.verify_oauth2_token(body.credential, g_requests.Request(), s.google_client_id)
    except ValueError:
        raise HTTPException(401, "Google token is not valid") from None
    if not claims.get("email_verified"):
        raise HTTPException(401, "Google email is not verified")
    # With two-step sign-in nobody is signed in yet: the second step takes the lock.
    user = service.get_user_by_email(db, claims["email"], lock=not s.mfa_required)
    if user is None:
        # Closed system: an owner must add the user first.
        log.warning("sign-in rejected: no access for this Google account")
        raise HTTPException(403, "This email has no access. Ask your account owner to add you.")
    if s.mfa_required:
        return {"mfa": mfa.begin(body.credential, user.email, "clinic")}
    _signed_in(db, response, user)
    return {"ok": True}


@router.post("/auth/mfa")
def login_mfa(body: MfaCode, response: Response, db: Session = Depends(get_db)):
    user = service.get_user_by_email(db, mfa.finish(body.ticket, body.code, "clinic"), lock=True)
    if user is None:  # removed between the two steps
        raise HTTPException(403, "This email has no access. Ask your account owner to add you.")
    _signed_in(db, response, user)
    return {"ok": True}


@router.post("/auth/dev-login")
def login_dev(body: DevLogin, response: Response, db: Session = Depends(get_db)):
    """Local development only. Disabled when AUTH_MODE=google."""
    if get_settings().auth_mode != "dev":
        raise HTTPException(404)
    user = service.get_user_by_email(db, body.email, lock=True)
    if user is None:
        raise HTTPException(403, "Unknown user")
    _signed_in(db, response, user)
    return {"ok": True}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(COOKIE_NAME)
    s = read_session(db, token)  # read before revoking: a support session names the clinic it was opened for
    support = (s.tenant_id, s.admin_email) if s is not None and s.user_id is None and s.tenant_id else None
    user_id = end_session(db, token)
    user = service.get_user(db, user_id) if user_id else None
    if user:
        audit.record(db, user.tenant_id, "logout", f"{user.email} signed out", actor_type="user", actor_id=str(user.id))
    elif support:
        audit.record(db, support[0], "platform_access_ended", f"Avishkar support left the clinic ({support[1]})",
                     actor_type="user", actor_id=f"platform admin {support[1]}")
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/auth/activity")
def activity(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """The web app calls this when the person uses the screen. It is what keeps a session from going idle."""
    sessions.touch(db, p.session_id)
    return {"ok": True}


@router.get("/auth/config")
def auth_config():
    s = get_settings()
    return {"mode": s.auth_mode, "google_client_id": s.google_client_id,
            "two_step": s.auth_mode == "google" and s.mfa_required,
            "region": s.region, "other_region_url": s.other_region_url}


@router.get("/version")
def version():
    """Public: the deploy checks it, and it answers "which version is in prod"."""
    s = get_settings()
    return {"version": s.app_version, "commit": s.app_commit, "region": s.region}


@router.get("/me")
def me(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    t = service.get_tenant(db, p.tenant_id)
    u = None if p.platform else service.get_user_by_email(db, p.email)
    return {
        "user": {"id": str(p.user_id) if p.user_id else None, "email": p.email, "name": u.name if u else "",
                 "role": p.role, "platform": p.platform,  # the app shows a banner while an Avishkar person is in
                 "role_name": service.get_role(db, p.tenant_id, u.custom_role_id).name if u and u.custom_role_id else None,
                 "permissions": sorted(p.permissions)},
        "tenant": {"id": str(t.id), "name": t.name, "location": t.location, "timezone": t.timezone,
                   "currency": service.currency(t),
                   "demo": service.demo_mode(t),  # the app shows a banner while demo mode is on
                   "quiet_hours_off": service.quiet_hours_off(t),
                   "sending_paused": service.sending_paused(t)},  # and while quiet hours are off
    }


@router.get("/team")
def team(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    names = {r.id: r.name for r in service.list_roles(db, p.tenant_id)}
    return [
        {"id": str(u.id), "email": u.email, "name": u.name, "role": u.role,
         "role_id": str(u.custom_role_id) if u.custom_role_id else None, "role_name": names.get(u.custom_role_id)}
        for u in service.list_users(db, p.tenant_id)
    ]


def _role_label(db: Session, tenant_id: uuid.UUID, u) -> str:
    if u.custom_role_id:
        return service.get_role(db, tenant_id, u.custom_role_id).name
    return "owner" if u.role == "owner" else "front desk"


@router.post("/team", status_code=201)
def add_team_member(body: NewUser, p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)):
    try:
        u = service.add_user(db, p.tenant_id, body.email, body.name, body.role, body.role_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    audit.record(db, p.tenant_id, "team_add", f"{p.email} added {u.email} as {_role_label(db, p.tenant_id, u)}",
                 actor_type=p.actor_type, actor_id=p.actor_id)
    return {"id": str(u.id)}


class RoleBody(BaseModel):
    role: str
    role_id: uuid.UUID | None = None


class CustomRoleBody(BaseModel):
    name: str = Field(max_length=200)
    permissions: list[str] = Field(max_length=50)


def _team_call(fn, *args):
    try:
        return fn(*args)
    except LookupError:
        raise HTTPException(404, "Not found") from None
    except service.TeamError as exc:
        raise HTTPException(409, str(exc)) from None


@router.patch("/team/{user_id}")
def change_member_role(user_id: uuid.UUID, body: RoleBody, p: Principal = Depends(require(perm.TEAM_MANAGE)),
                       db: Session = Depends(get_db)):
    u = _team_call(service.change_role, db, p.tenant_id, user_id, body.role, body.role_id)
    audit.record(db, p.tenant_id, "team_role", f"{p.email} changed {u.email} to {_role_label(db, p.tenant_id, u)}", actor_type="user", actor_id=p.email)
    return {"ok": True}


@router.delete("/team/{user_id}")
def remove_member(user_id: uuid.UUID, p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)):
    u = _team_call(service.remove_user, db, p.tenant_id, user_id, p.user_id)
    audit.record(db, p.tenant_id, "team_remove", f"{p.email} removed {u.email}", actor_type="user", actor_id=p.email)
    return {"ok": True}


# ---------- roles ----------

def _role_out(r) -> dict:
    return {"id": str(r.id), "name": r.name, "permissions": r.permissions}


def _role_audit(db: Session, p: Principal, event: str, verb: str, r) -> None:
    audit.record(db, p.tenant_id, event, f"{p.email} {verb} the role {r.name}", actor_type="user", actor_id=p.email,
                 meta={"permissions": r.permissions})


@router.get("/roles")
def roles(p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)):
    return {
        "roles": [_role_out(r) for r in service.list_roles(db, p.tenant_id)],
        "grantable": list(perm.GRANTABLE),
        "implies": {k: list(v) for k, v in perm.IMPLIES.items()},
        "built_in": {"owner": sorted(perm.OWNER), "staff": sorted(perm.FRONT_DESK)},
    }


@router.post("/roles", status_code=201)
def create_role(body: CustomRoleBody, p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)):
    r = _team_call(service.create_role, db, p.tenant_id, body.name, body.permissions)
    _role_audit(db, p, "role_created", "created", r)
    return _role_out(r)


@router.put("/roles/{role_id}")
def update_role(role_id: uuid.UUID, body: CustomRoleBody, p: Principal = Depends(require(perm.TEAM_MANAGE)),
                db: Session = Depends(get_db)):
    r = _team_call(service.update_role, db, p.tenant_id, role_id, body.name, body.permissions)
    _role_audit(db, p, "role_changed", "changed", r)
    return _role_out(r)


@router.delete("/roles/{role_id}")
def delete_role(role_id: uuid.UUID, p: Principal = Depends(require(perm.TEAM_MANAGE)), db: Session = Depends(get_db)):
    r = _team_call(service.delete_role, db, p.tenant_id, role_id)
    _role_audit(db, p, "role_deleted", "deleted", r)
    return {"ok": True}


# ---------- clinic settings ----------

class SettingsBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    location: str = Field(default="", max_length=200)
    timezone: str
    sms_from_number: str | None = None
    hipaa_baa_signed_on: date | None = None
    dormant_days: int = Field(ge=14, le=365)
    attribution_days: int | None = Field(None, ge=1, le=90)
    today_digest_size: int = Field(ge=1, le=50)
    max_messages_per_patient_per_7d: int = Field(ge=1, le=5)
    booking_url: str = Field(default="", max_length=300)
    review_url: str = Field(default="", max_length=300)
    language: Literal["en", "fr"] | None = None  # language of patient messages. None = leave as it is
    currency: Literal["USD", "EUR", "GBP", "CHF", "CAD"] | None = None  # of prices and sales. None = leave as it is
    # Test switch: do not hold texts for quiet hours. None = leave as it is.
    quiet_hours_off: bool | None = None
    # Demo / test mode. None = leave as it is.
    demo_mode: bool | None = None
    demo_phone: str | None = Field(default=None, max_length=20)
    demo_email: str | None = Field(default=None, max_length=320)

    @field_validator("demo_phone")
    @classmethod
    def _demo_phone(cls, v: str | None) -> str | None:
        return None if v is None else (service.normalize_sms_number(v) or "")

    @field_validator("demo_email")
    @classmethod
    def _demo_email(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None if v is None else ""
        from email_validator import EmailNotValidError, validate_email

        try:
            return validate_email(v.strip(), check_deliverability=False).normalized
        except EmailNotValidError:
            raise ValueError("Enter a valid demo email address") from None

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        return service.validate_timezone(v)

    @field_validator("sms_from_number")
    @classmethod
    def _phone(cls, v: str | None) -> str | None:
        return service.normalize_sms_sender(v)

    @field_validator("booking_url", "review_url")
    @classmethod
    def _url(cls, v: str) -> str:
        v = v.strip()
        if v and not v.startswith("https://"):
            raise ValueError("A link must start with https://")
        return v


def _settings_out(tenant) -> dict:
    baa = tenant.hipaa_baa_signed_at
    return {
        "name": tenant.name, "location": tenant.location, "timezone": tenant.timezone,
        "sms_from_number": tenant.sms_from_number, "hipaa_baa_signed_on": baa.date().isoformat() if baa else None,
        **service.read_settings(tenant),
        "limits": {k: list(v) for k, v in service.RULE_SETTINGS.items()},
    }


@router.get("/settings")
def get_settings_(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return _settings_out(service.get_tenant(db, p.tenant_id))


@router.put("/settings")
def put_settings(body: SettingsBody, p: Principal = Depends(require(perm.SETTINGS_MANAGE)), db: Session = Depends(get_db)):
    tenant = service.get_tenant(db, p.tenant_id)
    baa = datetime.combine(body.hipaa_baa_signed_on, datetime.min.time(), tzinfo=timezone.utc) if body.hipaa_baa_signed_on else None
    rules = {k: getattr(body, k) for k in service.RULE_SETTINGS if getattr(body, k) is not None} | {"booking_url": body.booking_url, "review_url": body.review_url}
    if body.language is not None:
        rules |= {"language": body.language}
    if body.currency is not None:
        rules |= {"currency": body.currency}
    if body.quiet_hours_off is not None:
        rules |= {"quiet_hours_off": body.quiet_hours_off}
    if body.demo_mode is not None:
        phone = body.demo_phone if body.demo_phone is not None else (tenant.settings or {}).get("demo_phone", "")
        email = body.demo_email if body.demo_email is not None else (tenant.settings or {}).get("demo_email", "")
        if body.demo_mode and not (phone or email):
            raise HTTPException(422, "Demo mode needs a demo phone or a demo email")
        rules |= {"demo_mode": body.demo_mode, "demo_phone": phone or "", "demo_email": email or ""}
    try:
        with db.begin_nested():
            changed = service.update_settings(
                db, tenant, name=body.name.strip(), location=body.location.strip(), timezone=body.timezone,
                sms_from_number=body.sms_from_number, hipaa_baa_signed_at=baa, rules=rules)
    except IntegrityError:
        raise HTTPException(409, "This SMS number is already used by another clinic") from None
    if changed:
        audit.record(db, p.tenant_id, "settings_changed", f"{p.email} changed settings: {', '.join(changed)}",
                     actor_type="user", actor_id=p.email, meta={"fields": changed})
    if "attribution_days" in changed:
        reports.attribute_outcomes(db, p.tenant_id)
    return _settings_out(tenant)

