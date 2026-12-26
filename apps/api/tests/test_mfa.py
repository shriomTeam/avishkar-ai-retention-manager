"""Two-step sign-in. Google is faked: these tests check that no session exists until the code is accepted."""

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core import mfa
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import ADMIN_COOKIE_NAME, COOKIE_NAME
from app.core.sessions import LoginSession
from app.main import create_app
from app.modules import tenancy


class FakeGoogle:
    def __init__(self):
        self.enrolled = False
        self.paths: list[str] = []

    def post(self, url, json, headers, timeout):
        path = url.split(".com/")[1]
        self.paths.append(path)
        assert headers == {"x-goog-api-key": "test-key"} and "test-key" not in url
        if path.endswith("signInWithIdp"):
            body = {"mfaPendingCredential": "pending", "mfaInfo": [{"mfaEnrollmentId": "f1"}]} if self.enrolled else {"idToken": "idt"}
        elif path.endswith("mfaEnrollment:start"):
            body = {"totpSessionInfo": {"sharedSecretKey": "JBSWY3DPEHPK3PXP", "sessionInfo": "s1"}}
        else:
            if json["totpVerificationInfo"]["verificationCode"] != "123456":
                return httpx.Response(400, json={"error": {"message": "INVALID_CODE : wrong"}})
            body = {"idToken": "idt2"}
        return httpx.Response(200, json=body)


@pytest.fixture
def google(db, monkeypatch, tenant):
    fake = FakeGoogle()
    s = get_settings()
    for name, value in {"auth_mode": "google", "google_client_id": "cid", "mfa_required": True,
                        "identity_api_key": "test-key", "platform_admin_emails": "admin@example.com"}.items():
        monkeypatch.setattr(s, name, value)
    monkeypatch.setattr(mfa.httpx, "post", fake.post)
    owner = next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner")
    fake.email = owner.email
    from google.oauth2 import id_token
    monkeypatch.setattr(id_token, "verify_oauth2_token",
                        lambda cred, *a: {"email": fake.email if cred == "good" else cred, "email_verified": True})
    return fake


@pytest.fixture
def client(db):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app)


def _sessions(db):
    return db.scalar(select(func.count()).select_from(LoginSession))


def test_first_sign_in_adds_an_authenticator_app(db, google, client):
    step = client.post("/api/auth/google", json={"credential": "good"}).json()["mfa"]
    assert step["step"] == "enroll" and step["secret"] == "JBSWY3DPEHPK3PXP" and step["qr"].startswith("data:image/svg")
    assert COOKIE_NAME not in client.cookies and _sessions(db) == 0
    assert client.get("/api/me").status_code == 401

    wrong = client.post("/api/auth/mfa", json={"ticket": step["ticket"], "code": "000000"})
    assert wrong.status_code == 401 and wrong.json()["detail"] == "The code is not correct" and _sessions(db) == 0

    assert client.post("/api/auth/mfa", json={"ticket": step["ticket"], "code": "123456"}).status_code == 200
    assert client.get("/api/me").status_code == 200
    assert google.paths[-1] == "v2/accounts/mfaEnrollment:finalize"


def test_later_sign_ins_ask_for_the_code(db, google, client):
    google.enrolled = True
    step = client.post("/api/auth/google", json={"credential": "good"}).json()["mfa"]
    assert step["step"] == "code" and "secret" not in step and _sessions(db) == 0
    assert client.post("/api/auth/mfa", json={"ticket": step["ticket"], "code": "123456"}).status_code == 200
    assert google.paths[-1] == "v2/accounts/mfaSignIn:finalize"


def test_a_ticket_works_only_where_it_was_made(db, google, client):
    google.enrolled = True
    ticket = client.post("/api/auth/google", json={"credential": "good"}).json()["mfa"]["ticket"]
    # not as an admin sign-in, not as a session cookie, and not when changed
    assert client.post("/api/admin/auth/mfa", json={"ticket": ticket, "code": "123456"}).status_code == 401
    client.cookies.set(COOKIE_NAME, ticket)
    assert client.get("/api/me").status_code == 401
    client.cookies.clear()
    assert client.post("/api/auth/mfa", json={"ticket": ticket[:-3] + "abc", "code": "123456"}).status_code == 401
    assert _sessions(db) == 0


def test_person_without_access_never_reaches_identity_platform(db, google, client):
    assert client.post("/api/auth/google", json={"credential": "stranger@example.com"}).status_code == 403
    assert client.post("/api/admin/auth/google", json={"credential": "stranger@example.com"}).status_code == 403
    assert google.paths == []


def test_admin_needs_the_code_too(db, google, client):
    google.email, google.enrolled = "admin@example.com", True
    step = client.post("/api/admin/auth/google", json={"credential": "good"}).json()["mfa"]
    assert ADMIN_COOKIE_NAME not in client.cookies
    assert client.post("/api/admin/auth/mfa", json={"ticket": step["ticket"], "code": "123456"}).status_code == 200
    assert client.get("/api/admin/me").status_code == 200


def test_missing_key_lets_nobody_in(db, google, client, monkeypatch):
    monkeypatch.setattr(get_settings(), "identity_api_key", "unset")
    assert client.post("/api/auth/google", json={"credential": "good"}).status_code == 503
    assert _sessions(db) == 0


def test_switched_off_keeps_one_step(db, google, client, monkeypatch):
    monkeypatch.setattr(get_settings(), "mfa_required", False)
    assert client.post("/api/auth/google", json={"credential": "good"}).json() == {"ok": True}
    assert google.paths == []
