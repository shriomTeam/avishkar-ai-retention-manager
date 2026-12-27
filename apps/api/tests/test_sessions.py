"""Sign-in sessions: idle timeout, maximum life, real logout."""

from datetime import timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_db, now_utc
from app.core.security import ADMIN_COOKIE_NAME, COOKIE_NAME
from app.core.sessions import LoginSession
from app.main import create_app
from app.modules import tenancy
from app.modules.audit import AuditEvent


@pytest.fixture
def new_client(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    return lambda: TestClient(app)


def _owner(db, tenant):
    return next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner")


@pytest.fixture
def owner(db, tenant, new_client):
    c = new_client()
    assert c.post("/api/auth/dev-login", json={"email": _owner(db, tenant).email}).status_code == 200
    return c


def _session(db, tenant) -> LoginSession:
    return db.scalar(select(LoginSession).where(LoginSession.user_id == _owner(db, tenant).id))


def _idle_for(db, tenant, minutes):
    _session(db, tenant).last_seen_at = now_utc() - timedelta(minutes=minutes)
    db.flush()


def test_idle_session_ends(db, tenant, owner):
    _idle_for(db, tenant, 14)
    assert owner.get("/api/me").status_code == 200
    _idle_for(db, tenant, 15)
    assert owner.get("/api/me").status_code == 401
    assert owner.post("/api/auth/activity").status_code == 401  # input cannot bring a dead session back


def test_only_input_keeps_a_session_alive(db, tenant, owner):
    _idle_for(db, tenant, 10)
    before = _session(db, tenant).last_seen_at
    owner.get("/api/me")
    owner.get("/api/today")  # pages refresh by themselves: that is not the person
    db.expire_all()
    assert _session(db, tenant).last_seen_at == before
    assert owner.post("/api/auth/activity").status_code == 200
    db.expire_all()
    assert _session(db, tenant).last_seen_at > before


def test_maximum_life_ends_an_active_session(db, tenant, owner):
    _session(db, tenant).expires_at = now_utc() - timedelta(seconds=1)
    db.flush()
    assert owner.get("/api/me").status_code == 401


def test_logout_kills_a_copied_cookie(db, tenant, owner, new_client):
    stolen = new_client()
    stolen.cookies.set(COOKIE_NAME, owner.cookies.get(COOKIE_NAME))
    assert stolen.get("/api/me").status_code == 200
    assert owner.post("/api/auth/logout").status_code == 200
    assert stolen.get("/api/me").status_code == 401
    kinds = db.scalars(select(AuditEvent.event_type).where(
        AuditEvent.tenant_id == tenant.id, AuditEvent.event_type.in_(("login", "logout"))).order_by(AuditEvent.id))
    assert list(kinds) == ["login", "logout"]


def test_logout_of_one_device_leaves_the_other(db, tenant, owner, new_client):
    phone = new_client()
    phone.post("/api/auth/dev-login", json={"email": _owner(db, tenant).email})
    owner.post("/api/auth/logout")
    assert phone.get("/api/me").status_code == 200


def test_removed_user_is_signed_out(db, tenant, owner, new_client):
    r = owner.post("/api/team", json={"email": "gone@example.com", "role": "staff"})
    staff = new_client()
    staff.post("/api/auth/dev-login", json={"email": "gone@example.com"})
    assert owner.delete(f"/api/team/{r.json()['id']}").status_code == 200
    assert staff.get("/api/me").status_code == 401


def test_a_cookie_without_a_session_is_refused(db, tenant, new_client):
    """Cookies from before sessions existed, and made-up ones."""
    c = new_client()
    u = _owner(db, tenant)
    for claims in ({"sub": str(u.id)}, {"sub": str(u.id), "sid": "not-an-id"}, {"sub": str(u.id), "sid": str(u.id)}):
        c.cookies.set(COOKIE_NAME, jwt.encode(claims, get_settings().session_secret, algorithm="HS256"))
        assert c.get("/api/me").status_code == 401


def test_admin_sessions_go_idle_and_log_out(db, new_client):
    c = new_client()
    assert c.post("/api/admin/auth/dev-login", json={"email": "admin@example.com"}).status_code == 200
    copy = new_client()
    copy.cookies.set(ADMIN_COOKIE_NAME, c.cookies.get(ADMIN_COOKIE_NAME))
    assert copy.get("/api/admin/me").status_code == 200
    assert c.post("/api/admin/auth/activity").status_code == 200
    c.post("/api/admin/auth/logout")
    assert copy.get("/api/admin/me").status_code == 401
    c.post("/api/admin/auth/dev-login", json={"email": "admin@example.com"})
    s = db.scalar(select(LoginSession).where(LoginSession.admin_email == "admin@example.com", LoginSession.revoked_at.is_(None)))
    s.last_seen_at = now_utc() - timedelta(minutes=15)
    db.flush()
    assert c.get("/api/admin/me").status_code == 401
