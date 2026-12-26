"""The activity log cannot be changed, so it stores no patient name. The name is looked up when the log is read."""

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.db import get_db
from app.main import create_app
from app.modules import actions, audit, tenancy


def test_log_lines_hold_no_name_but_read_with_it(db, tenant, make_patient, monkeypatch):
    p = make_patient(first_name="Jane", last_name="Roe")
    actions.create_action(db, p, "reactivation")
    stored = [e.summary for e in db.query(audit.AuditEvent).filter_by(patient_id=p.id)]
    assert stored and all("Jane" not in s and "Roe" not in s for s in stored)

    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app)
    email = next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner").email
    assert c.post("/api/auth/dev-login", json={"email": email}).status_code == 200
    assert any(e["summary"].startswith("Jane Roe - ") for e in c.get("/api/audit?days=1").json())
    assert "Jane Roe - " in c.get("/api/audit/export.csv?days=1").text
    assert c.get("/api/audit/export.pdf?days=1").content.startswith(b"%PDF")


def test_provider_errors_in_the_log_lose_numbers_and_addresses(db, tenant):
    e = audit.record(db, tenant.id, "blocked", "x", meta={"error": "The 'To' number +1 512 555 0142 or jane@example.com"})
    assert e.meta["error"] == "The 'To' number [number] or [email]"
