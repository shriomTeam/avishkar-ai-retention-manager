"""Two kinds of caller: a person (Google sign-in and a session cookie) and Google's own services (a signed token)."""

import hmac
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import jwt
from fastapi import HTTPException, Request, Response
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token

from monitor.config import get_settings

COOKIE = "monitor_session"


def sign_in(response: Response, email: str) -> None:
    s = get_settings()
    email = check_access(email)
    now = datetime.now(timezone.utc)
    token = jwt.encode({"sub": email, "iat": now, "exp": now + timedelta(hours=s.session_hours)}, s.session_secret, algorithm="HS256")
    response.set_cookie(COOKIE, token, httponly=True, secure=s.cookie_secure, samesite="lax", max_age=s.session_hours * 3600, path="/")


def google_email(credential: str) -> str:
    s = get_settings()
    if s.auth_mode != "google" or not s.google_client_id:
        raise HTTPException(400, "Google sign-in is not set up")
    try:
        claims = id_token.verify_oauth2_token(credential, GoogleRequest(), s.google_client_id)
    except ValueError:
        raise HTTPException(401, "Google token is not valid") from None
    if not claims.get("email_verified"):
        raise HTTPException(401, "Google email is not verified")
    return claims["email"]


def check_access(email: str) -> str:
    email = email.strip().lower()
    if email not in get_settings().emails_allowed:
        raise HTTPException(403, "This email has no access to the monitor")
    return email


def current_user(request: Request) -> str:
    """The allow list is read on every request, so removing an email takes access away at once."""
    s = get_settings()
    try:
        data = jwt.decode(request.cookies.get(COOKIE, ""), s.session_secret, algorithms=["HS256"])
        email = str(data["sub"]).lower()
    except (jwt.PyJWTError, KeyError):
        raise HTTPException(401, "Not signed in") from None
    if email not in s.emails_allowed:
        raise HTTPException(401, "Not signed in")
    return email


def check_origin(request: Request) -> None:
    """CSRF guard: a browser may change things only from the monitor's own pages."""
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Origin not allowed")


def require_machine(request: Request, service_account: str) -> None:
    """Pub/Sub and Cloud Scheduler send a token Google signed for this service's address."""
    s = get_settings()
    if s.is_local:
        token = request.headers.get("x-monitor-token", "")
        if s.events_token and hmac.compare_digest(token.encode(), s.events_token.encode()):
            return
        raise HTTPException(403, "Forbidden")
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token or not service_account:
        raise HTTPException(403, "Forbidden")
    try:
        claims = id_token.verify_oauth2_token(token, GoogleRequest(), s.push_audience)
    except ValueError:
        raise HTTPException(403, "Forbidden") from None
    if claims.get("email") != service_account or not claims.get("email_verified"):
        raise HTTPException(403, "Forbidden")
