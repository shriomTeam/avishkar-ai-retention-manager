"""Two-step sign-in: after Google, a code from an authenticator app (TOTP).

Google Identity Platform keeps the secrets and checks the codes. We only call its REST API, after we have verified
the Google account and seen that it has access here. Between the two steps the browser holds a short-lived signed
ticket, so it cannot swap the account. A session is made only after Google accepts the code.

The same flow as apps/api/app/core/mfa.py: the monitor is a separate service and imports nothing from the app.
"""

import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode

import httpx
import jwt
import segno
from fastapi import HTTPException

from monitor.config import get_settings

log = logging.getLogger(__name__)
API = "https://identitytoolkit.googleapis.com"
ISSUER = "Avishkar Monitor"
TICKET_MINUTES = 5


def _call(path: str, body: dict) -> dict:
    key = get_settings().identity_api_key
    if key in ("", "unset"):  # required but not set up: nobody gets in with one step
        log.error("two-step sign-in is required but IDENTITY_API_KEY is not set")
        raise HTTPException(503, "Two-step sign-in is not available")
    try:
        r = httpx.post(f"{API}/{path}", json=body, headers={"x-goog-api-key": key}, timeout=10)
        data = r.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "Two-step sign-in is not available") from None
    if r.status_code == 200:
        return data
    # Google's messages look like "INVALID_CODE : detail". Only the code is kept: no token or key is ever logged.
    error = str(data.get("error", {}).get("message", "")).split(" ")[0]
    log.warning("two-step sign-in failed: %s", error or r.status_code)
    if error == "TOO_MANY_ATTEMPTS_TRY_LATER":
        raise HTTPException(429, "Too many attempts. Wait and try again")
    if error in ("INVALID_CODE", "INVALID_VERIFICATION_CODE", "INVALID_TOTP_VERIFICATION_CODE", "TOTP_CHALLENGE_TIMEOUT"):
        raise HTTPException(401, "The code is not correct")
    if error in ("INVALID_MFA_PENDING_CREDENTIAL", "SESSION_EXPIRED", "INVALID_ID_TOKEN", "TOKEN_EXPIRED"):
        raise HTTPException(401, "Sign in again")
    raise HTTPException(503, "Two-step sign-in is not available")


def _ticket(email: str, audience: str, **data) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=TICKET_MINUTES)
    # `aud` also stops a ticket from being accepted as a session cookie.
    return jwt.encode({**data, "sub": email, "aud": f"mfa:{audience}", "exp": exp},
                      get_settings().session_secret, algorithm="HS256")


def begin(google_credential: str, email: str, audience: str) -> dict:
    """First step done. Returns what the sign-in screen needs for the second one."""
    project = get_settings().gcp_project
    signed_in = _call("v1/accounts:signInWithIdp", {
        "postBody": urlencode({"id_token": google_credential, "providerId": "google.com"}),
        "requestUri": f"https://{project}.firebaseapp.com", "returnSecureToken": True,
    })
    if signed_in.get("mfaPendingCredential"):
        ticket = _ticket(email, audience, pending=signed_in["mfaPendingCredential"],
                         factor=signed_in["mfaInfo"][0]["mfaEnrollmentId"])
        return {"step": "code", "ticket": ticket}

    # First sign-in: add the authenticator app now.
    info = _call("v2/accounts/mfaEnrollment:start",
                 {"idToken": signed_in["idToken"], "totpEnrollmentInfo": {}})["totpSessionInfo"]
    query = urlencode({"secret": info["sharedSecretKey"], "issuer": ISSUER,
                       "algorithm": info.get("hashingAlgorithm", "SHA1"),
                       "digits": info.get("verificationCodeLength", 6), "period": info.get("periodSec", 30)},
                      quote_via=quote)
    uri = f"otpauth://totp/{quote(ISSUER)}:{quote(email)}?{query}"
    ticket = _ticket(email, audience, id_token=signed_in["idToken"], enroll=info["sessionInfo"])
    return {"step": "enroll", "ticket": ticket, "secret": info["sharedSecretKey"],
            "qr": segno.make(uri, error="m").svg_data_uri(scale=4, border=2)}


def finish(ticket: str, code: str, audience: str) -> str:
    """Second step. Returns the email only if Google accepts the code."""
    try:
        data = jwt.decode(ticket, get_settings().session_secret, algorithms=["HS256"], audience=f"mfa:{audience}")
    except jwt.PyJWTError:
        raise HTTPException(401, "Sign in again") from None
    check = {"verificationCode": code.strip()}
    if "enroll" in data:
        _call("v2/accounts/mfaEnrollment:finalize", {
            "idToken": data["id_token"], "displayName": "Authenticator app",
            "totpVerificationInfo": {"sessionInfo": data["enroll"], **check}})
    else:
        _call("v2/accounts/mfaSignIn:finalize", {
            "mfaPendingCredential": data["pending"], "mfaEnrollmentId": data["factor"],
            "totpVerificationInfo": check})
    return data["sub"]
