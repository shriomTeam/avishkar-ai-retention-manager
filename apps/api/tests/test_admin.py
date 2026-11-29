"""Platform admin API: only allowed emails, and clinic creation is all-or-nothing."""

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.security import ADMIN_COOKIE_NAME, COOKIE_NAME, create_admin_token, create_session_token
from app.modules import tenancy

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
def admin(client):
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_token("admin@example.com"))
    return client


def test_no_session_is_rejected(client):
    assert client.get("/api/admin/clinics").status_code == 401


def test_clinic_owner_session_cannot_open_admin(client, db, tenant):
    owner = next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner")
    client.cookies.set(COOKIE_NAME, create_session_token(owner.id, tenant.id, "owner", owner.email))
    assert client.get("/api/admin/clinics").status_code == 401


def test_email_not_on_the_list_is_rejected(client):
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_token("someone@example.com"))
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


def test_add_user_to_clinic(admin):
    cid = admin.post("/api/admin/clinics", json=CLINIC).json()["id"]
    r = admin.post(f"/api/admin/clinics/{cid}/users", json={"email": "staff@glow.example.com", "role": "staff"})
    assert r.status_code == 201 and len(r.json()["users"]) == 2
    assert admin.post(f"/api/admin/clinics/{cid}/users", json={"email": "staff@glow.example.com"}).status_code == 409
    assert admin.post("/api/admin/clinics/00000000-0000-0000-0000-000000000000/users",
                      json={"email": "a@b.example.com"}).status_code == 404
