import uuid
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from google.auth.transport import requests as g_requests
from google.oauth2 import id_token
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import (
    COOKIE_NAME,
    Principal,
    create_session_token,
    current_principal,
    require_owner,
)
from app.modules import audit, reports
from app.modules.tenancy import service

router = APIRouter(tags=["auth"])


class GoogleLogin(BaseModel):
    credential: str  # Google ID token from Google Identity Services


class DevLogin(BaseModel):
    email: str  # dev only: allows seed addresses such as owner@radiance.test


class NewUser(BaseModel):
    email: EmailStr
    name: str = ""
    role: str = "staff"


def _set_cookie(response: Response, user) -> None:
    s = get_settings()
    token = create_session_token(user.id, user.tenant_id, user.role, user.email)
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, secure=s.cookie_secure, samesite="lax",
        max_age=s.session_hours * 3600, path="/",
    )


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
    user = service.get_user_by_email(db, claims["email"])
    if user is None:
        # Closed system: an owner must add the user first.
        raise HTTPException(403, "This email has no access. Ask your account owner to add you.")
    _set_cookie(response, user)
    audit.record(db, user.tenant_id, "login", f"{user.email} signed in", actor_type="user", actor_id=str(user.id))
    return {"ok": True}


@router.post("/auth/dev-login")
def login_dev(body: DevLogin, response: Response, db: Session = Depends(get_db)):
    """Local development only. Disabled when AUTH_MODE=google."""
    if get_settings().auth_mode != "dev":
        raise HTTPException(404)
    user = service.get_user_by_email(db, body.email)
    if user is None:
        raise HTTPException(403, "Unknown user")
    _set_cookie(response, user)
    return {"ok": True}


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/auth/config")
def auth_config():
    s = get_settings()
    return {"mode": s.auth_mode, "google_client_id": s.google_client_id}


@router.get("/me")
def me(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    t = service.get_tenant(db, p.tenant_id)
    u = service.get_user_by_email(db, p.email)
    return {
        "user": {"id": str(p.user_id), "email": p.email, "name": u.name if u else "", "role": p.role},
        "tenant": {"id": str(t.id), "name": t.name, "location": t.location, "timezone": t.timezone,
                   "currency": service.currency(t),
                   "demo": service.demo_mode(t),  # the app shows a banner while demo mode is on
                   "quiet_hours_off": service.quiet_hours_off(t)},  # and while quiet hours are off
    }


@router.get("/team")
def team(p: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    return [
        {"id": str(u.id), "email": u.email, "name": u.name, "role": u.role}
        for u in service.list_users(db, p.tenant_id)
    ]


@router.post("/team", status_code=201)
def add_team_member(body: NewUser, p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    try:
        u = service.add_user(db, p.tenant_id, body.email, body.name, body.role)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    audit.record(db, p.tenant_id, "team_add", f"{p.email} added {u.email} as {u.role}", actor_type="user", actor_id=str(p.user_id))
    return {"id": str(u.id)}


class RoleBody(BaseModel):
    role: str


def _team_call(fn, *args):
    try:
        return fn(*args)
    except LookupError:
        raise HTTPException(404, "User not found") from None
    except service.TeamError as exc:
        raise HTTPException(409, str(exc)) from None


@router.patch("/team/{user_id}")
def change_member_role(user_id: uuid.UUID, body: RoleBody, p: Principal = Depends(require_owner),
                       db: Session = Depends(get_db)):
    u = _team_call(service.change_role, db, p.tenant_id, user_id, body.role)
    audit.record(db, p.tenant_id, "team_role", f"{p.email} changed {u.email} to {u.role}", actor_type="user", actor_id=p.email)
    return {"ok": True}


@router.delete("/team/{user_id}")
def remove_member(user_id: uuid.UUID, p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
    u = _team_call(service.remove_user, db, p.tenant_id, user_id, p.user_id)
    audit.record(db, p.tenant_id, "team_remove", f"{p.email} removed {u.email}", actor_type="user", actor_id=p.email)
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
        return service.normalize_sms_number(v)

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
def put_settings(body: SettingsBody, p: Principal = Depends(require_owner), db: Session = Depends(get_db)):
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

