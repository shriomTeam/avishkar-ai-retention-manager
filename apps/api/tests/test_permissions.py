"""Who may do what: every route has a guard, and front desk and custom roles get only what they were given."""

import uuid

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core import permissions as perm
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import current_admin, current_admin_session, current_principal
from app.main import create_app
from app.modules import tenancy

# Routes with no permission on purpose. A new route must get a guard, or be added here and reviewed.
PUBLIC = {
    "/healthz", "/health", "/api/admin/auth/google", "/api/admin/auth/dev-login", "/api/admin/auth/logout",
    "/api/auth/google", "/api/auth/mfa", "/api/admin/auth/mfa", "/api/auth/dev-login", "/api/auth/logout", "/api/auth/config", "/api/unsubscribe/{token}",
    "/api/version",  # version, commit and region only: the deploy check and "what runs in prod"
   
    "/webhooks/twilio/sms", "/webhooks/twilio/status", "/webhooks/sendgrid/events", "/webhooks/pms/{token}",
    "/webhooks/whatsapp/meta",  # signed by Meta (app secret) or answered with the verify token
}
ANY_USER = {  # any signed-in person of the clinic: no patient data
    ("POST", "/api/auth/activity"), ("GET", "/api/me"), ("GET", "/api/team"), ("GET", "/api/settings"), ("GET", "/api/brand-voice"),
    ("GET", "/api/connections"), ("GET", "/api/sending-rules"), ("GET", "/api/sms"), ("GET", "/api/whatsapp"),
    ("GET", "/api/email"), ("POST", "/api/translate"),
    ("GET", "/api/whatsapp/connect"), ("GET", "/api/whatsapp/connect/config"),  # the status holds no secret
}


def _calls(dependant):
    for d in dependant.dependencies:
        yield d.call
        yield from _calls(d)


def test_every_route_has_a_guard():
    open_routes = set()
    for route in create_app().routes:
        if not isinstance(route, APIRoute) or route.path in PUBLIC:
            continue
        calls = list(_calls(route.dependant))
        if current_admin in calls or current_admin_session in calls or any(hasattr(c, "permission") for c in calls):
            continue
        assert current_principal in calls, f"{route.path} is open to anyone"
        open_routes |= {(m, route.path) for m in route.methods}
    assert open_routes == ANY_USER


def test_front_desk_and_unknown_roles():
    assert perm.effective("owner", None) == perm.OWNER
    desk = perm.effective("staff", None)
    assert perm.MESSAGES_SEND in desk and perm.DNC_SET in desk
    for denied in (perm.MESSAGES_BULK_SEND, perm.DNC_LIFT, perm.AUDIT_EXPORT, perm.SETTINGS_MANAGE, perm.TEAM_MANAGE):
        assert denied not in desk
    assert perm.effective("support", None) == frozenset()
    assert perm.effective("custom", [perm.TEAM_MANAGE, "made.up"]) == frozenset()  # never more than grantable


def test_expand_adds_what_a_permission_needs():
    assert perm.expand([perm.DNC_LIFT]) == [perm.PATIENTS_VIEW, perm.DNC_SET, perm.DNC_LIFT]
    with pytest.raises(ValueError):
        perm.expand([perm.TEAM_MANAGE])


@pytest.mark.parametrize("chosen", [perm.AUDIT_VIEW, perm.AUDIT_EXPORT])
def test_the_activity_log_needs_patient_access(chosen):
    """Its entries and exports name patients."""
    assert perm.PATIENTS_VIEW in perm.expand([chosen])


@pytest.fixture
def client_for(db, tenant, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db

    def _client(email):
        c = TestClient(app)
        assert c.post("/api/auth/dev-login", json={"email": email}).status_code == 200
        return c

    return _client


@pytest.fixture
def owner(db, tenant, client_for):
    return client_for(next(u.email for u in tenancy.list_users(db, tenant.id) if u.role == "owner"))


def _member(owner, client_for, role="staff", role_id=None):
    email = f"m-{uuid.uuid4().hex[:8]}@example.com"
    r = owner.post("/api/team", json={"email": email, "role": role, "role_id": role_id})
    assert r.status_code == 201, r.text
    return client_for(email), r.json()["id"]


def _role(owner, name, *permissions):
    r = owner.post("/api/roles", json={"name": name, "permissions": list(permissions)})
    assert r.status_code == 201, r.text
    return r.json()


def test_front_desk_is_refused_what_owners_do(owner, client_for):
    desk, _ = _member(owner, client_for)
    assert desk.get("/api/today").status_code == 200
    assert desk.get("/api/audit").status_code == 200
    refused = [
        desk.post("/api/actions/bulk-send", json={"channel": "sms"}),
        desk.post("/api/actions/approve-bulk", json={"ids": []}),
        desk.get("/api/audit/export.csv"),
        desk.get("/api/audit/export.pdf"),
        desk.get("/api/bulk-email/dormant"),
        desk.delete(f"/api/patients/{uuid.uuid4()}/suppression"),
        desk.get("/api/roles"),
        desk.post("/api/roles", json={"name": "Me", "permissions": ["audit.export"]}),
        desk.post("/api/team", json={"email": "x@example.com", "role": "owner"}),
    ]
    assert [r.status_code for r in refused] == [403] * len(refused)


def test_custom_role_gives_exactly_what_was_chosen_and_changes_at_once(owner, client_for):
    role = _role(owner, "Marketing", "messages.bulk_send")
    assert role["permissions"] == ["patients.view", "messages.bulk_send"]
    user, _ = _member(owner, client_for, "custom", role["id"])
    me = user.get("/api/me").json()["user"]
    assert me["role_name"] == "Marketing" and me["permissions"] == ["messages.bulk_send", "patients.view"]
    assert user.post("/api/actions/approve-bulk", json={"ids": []}).status_code == 200
    assert user.get("/api/audit").status_code == 403
    assert user.get("/api/reports").status_code == 403
    assert user.post("/api/rules/run").status_code == 403
    assert owner.put(f"/api/roles/{role['id']}", json={"name": "Auditor", "permissions": ["audit.export"]}).status_code == 200
    assert user.get("/api/audit/export.csv").status_code == 200  # same cookie, new rights
    assert user.post("/api/actions/approve-bulk", json={"ids": []}).status_code == 403


def test_custom_role_rules(owner, client_for):
    role = _role(owner, "Lead", "reports.view")
    bad = [
        {"name": "lead", "permissions": ["reports.view"]},  # same name, other case
        {"name": "Front desk", "permissions": ["reports.view"]},
        {"name": "  ", "permissions": ["reports.view"]},
        {"name": "x" * 61, "permissions": ["reports.view"]},
        {"name": "Boss", "permissions": ["team.manage"]},
        {"name": "Typo", "permissions": ["patients.veiw"]},
        {"name": "Empty", "permissions": []},
    ]
    assert [owner.post("/api/roles", json=b).status_code for b in bad] == [409] * len(bad)
    user, user_id = _member(owner, client_for, "custom", role["id"])
    assert owner.delete(f"/api/roles/{role['id']}").status_code == 409  # in use
    assert owner.patch(f"/api/team/{user_id}", json={"role": "staff"}).status_code == 200
    assert user.get("/api/me").json()["user"]["role_name"] is None
    assert owner.delete(f"/api/roles/{role['id']}").status_code == 200
    assert owner.patch(f"/api/team/{user_id}", json={"role": "custom", "role_id": role["id"]}).status_code == 409
    assert owner.patch(f"/api/team/{user_id}", json={"role": "custom"}).status_code == 409


def test_a_clinic_cannot_see_or_use_another_clinics_role(db, owner, client_for):
    other = tenancy.create_tenant_with_owner(db, "Other", "", "other-boss@example.com", "O")
    theirs = tenancy.create_role(db, other.id, "Theirs", ["reports.view"])
    assert theirs.name not in [r["name"] for r in owner.get("/api/roles").json()["roles"]]
    body = {"name": "Mine now", "permissions": ["audit.export"]}
    assert owner.put(f"/api/roles/{theirs.id}", json=body).status_code == 404
    assert owner.delete(f"/api/roles/{theirs.id}").status_code == 404
    r = owner.post("/api/team", json={"email": "y@example.com", "role": "custom", "role_id": str(theirs.id)})
    assert r.status_code == 400


def test_role_changes_are_in_the_activity_log(owner):
    role = _role(owner, "Logged", "reports.view")
    owner.delete(f"/api/roles/{role['id']}")
    kinds = [e["event_type"] for e in owner.get("/api/audit").json()]
    assert "role_created" in kinds and "role_deleted" in kinds


def test_editing_services_needs_the_templates_permission(owner, client_for):
    """Services were edited with templates.manage before they had their own page: custom roles keep that access."""
    writer, _ = _member(owner, client_for, role="custom", role_id=_role(owner, "Writer", perm.TEMPLATES_MANAGE)["id"])
    assert writer.post("/api/services", json={"name": "Hydrafacial"}).status_code == 201
    desk, _ = _member(owner, client_for)
    assert desk.get("/api/services").status_code == 200
    assert desk.post("/api/services", json={"name": "Peel"}).status_code == 403
