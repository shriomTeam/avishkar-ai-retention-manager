"""Platform admin API: only allowed emails, and clinic creation is all-or-nothing."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import ADMIN_COOKIE_NAME, COOKIE_NAME, create_admin_token, create_session_token
from app.modules import audit, patients, tenancy

CLINIC = {"name": "Glow Med Spa", "location": "Austin, TX", "timezone": "America/Chicago",
          "sms_from_number": "+15125550100", "owner_email": "owner@glow.example.com", "owner_name": "Gia"}


@pytest.fixture
def client(db):
    from app.main import app

    def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def admin(client, db):
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_token(db, "admin@example.com"))
    return client


def test_no_session_is_rejected(client):
    assert client.get("/api/admin/clinics").status_code == 401


def test_clinic_owner_session_cannot_open_admin(client, db, tenant):
    owner = next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner")
    client.cookies.set(COOKIE_NAME, create_session_token(db, owner.id))
    assert client.get("/api/admin/clinics").status_code == 401


def test_email_not_on_the_list_is_rejected(client, db):
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_token(db, "someone@example.com"))
    assert client.get("/api/admin/clinics").status_code == 401


def test_create_clinic_then_owner_exists(admin, db):
    r = admin.post("/api/admin/clinics", json=CLINIC)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "Glow Med Spa" and body["users"][0]["role"] == "owner"
    assert tenancy.get_tenant_by_sms_number(db, "+15125550100") is not None
    assert any(c["name"] == "Glow Med Spa" for c in admin.get("/api/admin/clinics").json())


def test_duplicate_owner_email_is_refused_and_leaves_nothing(admin):
    assert admin.post("/api/admin/clinics", json=CLINIC).status_code == 201
    again = {**CLINIC, "name": "Second", "sms_from_number": "+15125550101"}
    assert admin.post("/api/admin/clinics", json=again).status_code == 409
    assert not any(c["name"] == "Second" for c in admin.get("/api/admin/clinics").json())


def test_duplicate_sms_number_is_refused(admin):
    assert admin.post("/api/admin/clinics", json=CLINIC).status_code == 201
    other = {**CLINIC, "name": "Other", "owner_email": "x@other.example.com"}
    assert admin.post("/api/admin/clinics", json=other).status_code == 409
    assert not any(c["name"] == "Other" for c in admin.get("/api/admin/clinics").json())


@pytest.mark.parametrize("field,value", [("timezone", "Mars/Base"), ("sms_from_number", "555-0100"), ("owner_email", "not-an-email")])
def test_bad_input_is_422(admin, field, value):
    assert admin.post("/api/admin/clinics", json={**CLINIC, field: value}).status_code == 422


def _correct(c, clinic_id, email):
    return c.post(f"/api/admin/clinics/{clinic_id}/owner-email", json={"email": email})


def test_admin_cannot_add_users_to_a_clinic(admin):
    cid = admin.post("/api/admin/clinics", json=CLINIC).json()["id"]
    r = admin.post(f"/api/admin/clinics/{cid}/users", json={"email": "me@avishkar.example.com", "role": "owner"})
    assert r.status_code == 404


def test_owner_email_can_be_corrected_before_first_sign_in(admin, db):
    made = admin.post("/api/admin/clinics", json=CLINIC).json()
    assert made["in_use"] is False
    r = _correct(admin, made["id"], "Sara@Glow.example.com")
    assert r.status_code == 200, r.text
    assert [u["email"] for u in r.json()["users"]] == ["sara@glow.example.com"]
    assert [u.email for u in tenancy.list_users(db, uuid.UUID(made["id"]))] == ["sara@glow.example.com"]
    log = db.query(audit.AuditEvent).filter_by(event_type="owner_email_corrected").one()
    assert CLINIC["owner_email"] in log.summary and "sara@glow.example.com" in log.summary
    assert log.actor_id.startswith("platform admin")


def test_owner_email_is_locked_after_sign_in(admin, db, monkeypatch):
    cid = admin.post("/api/admin/clinics", json=CLINIC).json()["id"]
    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    assert admin.post("/api/auth/dev-login", json={"email": CLINIC["owner_email"]}).status_code == 200
    assert _correct(admin, cid, "me@avishkar.example.com").status_code == 409
    assert [u.email for u in tenancy.list_users(db, uuid.UUID(cid))] == [CLINIC["owner_email"]]
    assert next(c for c in admin.get("/api/admin/clinics").json() if c["id"] == cid)["in_use"] is True


def test_owner_email_is_locked_when_the_clinic_has_patients(admin, db):
    cid = admin.post("/api/admin/clinics", json=CLINIC).json()["id"]
    patients.upsert_patient(db, uuid.UUID(cid), "csv", "1", first_name="Ana")
    assert _correct(admin, cid, "me@avishkar.example.com").status_code == 409


def test_correction_refuses_bad_or_taken_email_and_unknown_clinic(admin, client):
    cid = admin.post("/api/admin/clinics", json=CLINIC).json()["id"]
    other = {**CLINIC, "name": "Other", "owner_email": "x@other.example.com", "sms_from_number": "+15125550101"}
    assert admin.post("/api/admin/clinics", json=other).status_code == 201
    assert _correct(admin, cid, "x@other.example.com").status_code == 409
    assert _correct(admin, cid, "not-an-email").status_code == 422
    assert _correct(admin, "00000000-0000-0000-0000-000000000000", "a@b.example.com").status_code == 404
    assert _correct(admin, cid, CLINIC["owner_email"]).status_code == 200  # no change is not an error
    client.cookies.clear()
    assert _correct(client, cid, "a@b.example.com").status_code == 401
