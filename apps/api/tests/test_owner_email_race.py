"""A correction of the owner email and the owner's sign-in must not overlap. Two real database connections."""

import threading
import uuid

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core import sessions
from app.core.config import get_settings
from app.modules import audit, tenancy
from app.modules.admin import router as admin_router
from app.modules.tenancy import router as tenancy_router

WAIT = 0.5  # long enough to see that the other side is waiting


@pytest.fixture
def clinic(engine, monkeypatch):
    """Committed for real, so two connections can see it. Removed afterwards."""
    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    mark = uuid.uuid4().hex[:8]
    with Session(engine) as db:
        t = tenancy.create_tenant_with_owner(db, "Race", "", f"sara-{mark}@example.com", "Sara")
        db.commit()
        tid, email = t.id, f"sara-{mark}@example.com"
    yield tid, email, f"other-{mark}@example.com"
    with Session(engine) as db:
        ids = [u.id for u in tenancy.list_users(db, tid)]
        db.execute(delete(sessions.LoginSession).where(sessions.LoginSession.user_id.in_(ids)))
        db.execute(delete(audit.AuditEvent).where(audit.AuditEvent.tenant_id == tid))
        db.execute(delete(tenancy.User).where(tenancy.User.tenant_id == tid))
        db.execute(delete(tenancy.Tenant).where(tenancy.Tenant.id == tid))
        db.commit()


def _run(engine, fn, out: list) -> threading.Thread:
    """One request: its own transaction, committed at the end."""
    def work():
        with Session(engine) as db:
            try:
                fn(db)
                db.commit()
                out.append(200)
            except HTTPException as exc:
                out.append(exc.status_code)

    t = threading.Thread(target=work, daemon=True)
    t.start()
    return t


def _sign_in(email):
    return lambda db: tenancy_router.login_dev(tenancy_router.DevLogin(email=email), Response(), db)


def _correct(tid, email):
    return lambda db: admin_router.correct_owner_email(
        tid, admin_router.OwnerEmailIn(email=email), "admin@example.com", db)


def _pause_after(monkeypatch, module, name):
    """Stop one request just after `module.name` returns, until the test lets it go."""
    reached, go, real = threading.Event(), threading.Event(), getattr(module, name)

    def paused(*a, **k):
        value = real(*a, **k)
        reached.set()
        go.wait(10)
        return value

    monkeypatch.setattr(module, name, paused)
    return reached, go


def test_sign_in_first_then_the_correction_is_refused(engine, clinic, monkeypatch):
    tid, email, other = clinic
    reached, go = _pause_after(monkeypatch, tenancy_router, "_signed_in")
    signed, corrected = [], []
    a = _run(engine, _sign_in(email), signed)
    assert reached.wait(10)
    b = _run(engine, _correct(tid, other), corrected)
    b.join(WAIT)
    assert b.is_alive(), "the correction did not wait for the sign-in"
    go.set()
    a.join(10), b.join(10)
    assert (signed, corrected) == ([200], [409])


def test_correction_first_then_the_old_email_cannot_sign_in(engine, clinic, monkeypatch):
    tid, email, other = clinic
    reached, go = _pause_after(monkeypatch, admin_router, "_in_use")
    signed, corrected = [], []
    a = _run(engine, _correct(tid, other), corrected)
    assert reached.wait(10)
    b = _run(engine, _sign_in(email), signed)
    b.join(WAIT)
    go.set()
    a.join(10), b.join(10)
    assert (corrected, signed) == ([200], [403])
