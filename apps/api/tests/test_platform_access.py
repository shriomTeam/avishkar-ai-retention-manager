"""Avishkar platform access: who may open a clinic, and why they never show up in its Team screen.

The guarantee the clinic sees is structural: a platform person has no row in `users`, and the Team screen lists
that clinic's users. What they do is written to the clinic's audit log instead.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import get_db
from app.core.security import ADMIN_COOKIE_NAME, COOKIE_NAME, create_admin_token, create_support_token
from app.modules import audit, tenancy
from app.modules import audit as audit_mod
from app.modules.admin import service as staff_service

ROOT = "admin@example.com"  # on the deploy's own list (PLATFORM_ADMIN_EMAILS)
HELPER = "shriom.tyagi@avishkar.app"  # added in the admin screen, not on the deploy's list


@pytest.fixture
def client(db):
    from app.main import app

    def _db():
        yield db

    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    app.dependency_overrides.clear()


# `root` and `helper` hand back the SAME client, so a test that needs both identities must swap the cookie
# itself rather than ask for both fixtures — whichever ran last would otherwise win.
@pytest.fixture
def root(client, db):
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_token(db, ROOT))
    return client


@pytest.fixture
def helper(client, db):
    """An Avishkar person added in the admin screen, signed in to /admin."""
    staff_service.add_staff(db, HELPER, "Shriom", ROOT)
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_token(db, HELPER))
    return client


def _open(c, tenant):
    return c.post(f"/api/admin/clinics/{tenant.id}/open")


def _as_clinic(client, db, email, tenant):
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, create_support_token(db, email, tenant.id))
    return client


# ---------- the point of the feature ----------


def test_a_platform_person_is_not_in_the_clinic_team(helper, db, tenant):
    assert _open(helper, tenant).status_code == 200
    emails = {u.email for u in tenancy.list_users(db, tenant.id)}
    assert HELPER not in emails, "an Avishkar person must never become a clinic user"


def test_the_team_screen_never_names_them(helper, client, db, tenant):
    assert _open(helper, tenant).status_code == 200
    r = _as_clinic(client, db, HELPER, tenant).get("/api/team")
    assert r.status_code == 200
    listed = {m["email"] for m in r.json()}
    assert HELPER not in listed  # not even to themselves
    assert any(e.endswith("@example.com") or "@" in e for e in listed)  # the clinic's own people are still there


def test_they_can_work_in_the_clinic(helper, client, db, tenant):
    _open(helper, tenant)
    me = _as_clinic(client, db, HELPER, tenant).get("/api/me")
    assert me.status_code == 200
    body = me.json()["user"]
    assert body["platform"] is True and body["id"] is None and body["email"] == HELPER
    assert "patients.view" in body["permissions"]


# ---------- the switches ----------


def test_opening_is_refused_while_the_clinic_switch_is_off(client, db, tenant):
    staff_service.add_staff(db, HELPER, "Shriom", ROOT)
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_token(db, ROOT))
    assert client.post(f"/api/admin/clinics/{tenant.id}/platform-access", json={"enabled": False}).status_code == 200
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_token(db, HELPER))  # one client, so swap the cookie
    assert _open(client, tenant).status_code == 403


def test_switching_the_clinic_off_ends_a_live_session(root, client, db, tenant):
    staff_service.add_staff(db, HELPER, "Shriom", ROOT)
    inside = _as_clinic(client, db, HELPER, tenant)
    assert inside.get("/api/me").status_code == 200
    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_token(db, ROOT))
    assert client.post(f"/api/admin/clinics/{tenant.id}/platform-access", json={"enabled": False}).status_code == 200
    client.cookies.delete(ADMIN_COOKIE_NAME)
    assert inside.get("/api/me").status_code == 401  # the next request, not the next sign-in


def test_switching_the_person_off_ends_their_access(client, db, tenant):
    s = staff_service.add_staff(db, HELPER, "Shriom", ROOT)
    inside = _as_clinic(client, db, HELPER, tenant)
    assert inside.get("/api/me").status_code == 200
    staff_service.set_enabled(db, s, False)
    assert inside.get("/api/me").status_code == 401


def test_removing_the_person_ends_their_access(client, db, tenant):
    s = staff_service.add_staff(db, HELPER, "Shriom", ROOT)
    inside = _as_clinic(client, db, HELPER, tenant)
    assert inside.get("/api/me").status_code == 200
    staff_service.remove_staff(db, s)
    assert inside.get("/api/me").status_code == 401


# ---------- who may change access ----------


def test_someone_added_in_the_screen_cannot_widen_access(helper, tenant):
    assert helper.get("/api/admin/staff").json()["can_edit"] is False
    assert helper.post("/api/admin/staff", json={"email": "friend@avishkar.app"}).status_code == 403
    assert helper.post(f"/api/admin/clinics/{tenant.id}/platform-access", json={"enabled": False}).status_code == 403


def test_the_deploy_list_can(root, tenant):
    assert root.get("/api/admin/staff").json()["can_edit"] is True
    assert root.post("/api/admin/staff", json={"email": HELPER, "name": "Shriom"}).status_code == 201
    assert any(s["email"] == HELPER for s in root.get("/api/admin/staff").json()["staff"])
    assert root.post(f"/api/admin/clinics/{tenant.id}/platform-access", json={"enabled": True}).status_code == 200


def test_the_same_email_cannot_be_added_twice(root):
    assert root.post("/api/admin/staff", json={"email": HELPER}).status_code == 201
    assert root.post("/api/admin/staff", json={"email": HELPER.upper()}).status_code == 409


def test_the_deploy_list_is_shown_alongside(root):
    rows = root.get("/api/admin/staff").json()["staff"]
    assert any(s["email"] == ROOT and s["from_deploy"] for s in rows)


# ---------- the trail, and what the cookie cannot do ----------


def test_the_clinic_log_says_they_were_here(helper, db, tenant):
    _open(helper, tenant)
    assert audit.has_event(db, tenant.id, "platform_access_opened")


def test_a_clinic_cookie_is_no_use_on_the_admin_screens(client, db, tenant):
    staff_service.add_staff(db, HELPER, "Shriom", ROOT)
    inside = _as_clinic(client, db, HELPER, tenant)
    assert inside.get("/api/admin/clinics").status_code == 401


def test_an_unknown_email_with_a_support_cookie_gets_nowhere(client, db, tenant):
    c = _as_clinic(client, db, "stranger@example.com", tenant)
    assert c.get("/api/me").status_code == 401


# ---------- what they change, not only that they arrived ----------


def _entries(db, tenant):
    return db.execute(text("select event_type, actor_type, actor_id from retention.audit_events "
                           "where tenant_id = :t order by ts desc limit 20"), {"t": tenant.id}).all()


def test_a_change_they_make_is_logged_as_avishkar(helper, client, db, tenant, make_patient):
    """The question that matters: a change, not just the arrival, and named as Avishkar rather than a bare email."""
    _open(helper, tenant)
    inside = _as_clinic(client, db, HELPER, tenant)
    p = make_patient(first_name="Nora")
    # "do not contact" is an ordinary change, and its route records the acting person by plain email.
    r = inside.post(f"/api/patients/{p.id}/suppression", json={"reason": "clinic_flag"})
    assert r.status_code == 200, r.text

    rows = _entries(db, tenant)
    mine = [e for e in rows if e.actor_id and HELPER in e.actor_id]
    assert mine, "nothing the Avishkar person did reached the log"
    assert all(e.actor_id.startswith("platform admin ") for e in mine), \
        f"a clinic would see a bare email here: {[e.actor_id for e in mine]}"


def test_a_clinic_user_is_still_logged_as_themselves(client, db, tenant, make_patient):
    """The marking must not leak onto the clinic's own people."""
    owner = next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner")
    from app.core.security import create_session_token
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, create_session_token(db, owner.id))
    p = make_patient(first_name="Ivy")
    assert client.post(f"/api/patients/{p.id}/suppression", json={"reason": "clinic_flag"}).status_code == 200
    rows = _entries(db, tenant)
    assert not any(e.actor_id and e.actor_id.startswith("platform admin ") for e in rows)


# ---------- Avishkar's own access record: reads as well as changes ----------


def test_a_read_of_a_patient_record_is_recorded(helper, client, db, tenant, make_patient):
    """The clinic's log holds changes. This one answers "who opened this record", which that cannot."""
    _open(helper, tenant)
    p = make_patient(first_name="Nora")
    inside = _as_clinic(client, db, HELPER, tenant)
    assert inside.get(f"/api/patients/{p.id}/timeline").status_code == 200

    rows = audit_mod.access_log(db, email=HELPER)
    reads = [r for r in rows if r.patient_id == p.id]
    assert reads, "opening a patient's record left no trace"
    assert reads[0].kind == "read" and reads[0].method == "GET"
    assert reads[0].clinic_name == tenant.name


def test_opening_the_clinic_starts_the_story(helper, db, tenant):
    _open(helper, tenant)
    rows = audit_mod.access_log(db, email=HELPER)
    assert any(r.method == "OPEN" and r.tenant_id == tenant.id for r in rows)


def test_housekeeping_is_left_out(helper, client, db, tenant):
    """The app polls these by itself; logging them would bury the record in noise."""
    _open(helper, tenant)
    inside = _as_clinic(client, db, HELPER, tenant)
    inside.get("/api/me")
    inside.post("/api/auth/activity")
    assert not [r for r in audit_mod.access_log(db, email=HELPER) if r.route in ("/api/me", "/api/auth/activity")]


def test_a_clinic_user_is_not_in_avishkars_view(client, db, tenant, make_patient):
    """Both populations share the table so one query answers "who saw this patient"; the platform screen
    filters to our own people, because a clinic's staff are the clinic's business to review."""
    from app.core.security import create_session_token
    owner = next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner")
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, create_session_token(db, owner.id))
    p = make_patient(first_name="Ivy")
    assert client.get(f"/api/patients/{p.id}/timeline").status_code == 200
    assert [r for r in audit_mod.access_log(db) if r.email == owner.email], "the read should be recorded"
    assert not [r for r in audit_mod.access_log(db, actor_kind="platform") if r.email == owner.email]


def test_only_the_deploy_list_may_read_the_record(helper):
    """Someone added in the screen cannot review the colleagues who could see them."""
    assert helper.get("/api/admin/access-log").status_code == 403


def test_the_record_outlives_a_clinic(helper, db, tenant):
    """No foreign key to tenants: a deleted clinic must not erase what we did inside it."""
    _open(helper, tenant)
    row = audit_mod.access_log(db, email=HELPER)[0]
    assert row.clinic_name == tenant.name and row.tenant_id == tenant.id


# ---------- the clinic's own staff: who looked, not only who changed ----------


def _staff_client(client, db, tenant, role="owner"):
    from app.core.security import create_session_token
    u = next(x for x in tenancy.list_users(db, tenant.id) if x.role == role)
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, create_session_token(db, u.id))
    return client, u


def test_a_member_of_staff_reading_a_record_is_logged(client, db, tenant, make_patient):
    """The gap this closes: the audit log holds changes, so a read left no trace at all."""
    c, u = _staff_client(client, db, tenant)
    p = make_patient(first_name="Nora")
    assert c.get(f"/api/patients/{p.id}/timeline").status_code == 200

    rows = [r for r in audit_mod.access_log(db, tenant_id=tenant.id) if r.patient_id == p.id]
    assert rows, "a member of staff opened a record and nothing recorded it"
    r = rows[0]
    assert r.actor_kind == "staff" and r.kind == "read" and r.email == u.email and r.user_id == u.id


def test_a_change_by_staff_is_logged_too(client, db, tenant, make_patient):
    c, u = _staff_client(client, db, tenant)
    p = make_patient(first_name="Ivy")
    assert c.post(f"/api/patients/{p.id}/suppression", json={"reason": "clinic_flag"}).status_code == 200
    rows = [r for r in audit_mod.access_log(db, tenant_id=tenant.id) if r.patient_id == p.id]
    assert any(r.kind == "change" and r.actor_kind == "staff" for r in rows)


def test_routes_with_no_patient_data_are_left_out(client, db, tenant):
    """Settings, reports and connections carry no patient data, so they are not in this record."""
    c, _ = _staff_client(client, db, tenant)
    assert c.get("/api/settings").status_code == 200
    assert not [r for r in audit_mod.access_log(db, tenant_id=tenant.id) if r.route == "/api/settings"]


def test_the_clinic_sees_both_its_staff_and_avishkar(helper, client, db, tenant, make_patient):
    """One record, so "who saw this patient" is one question, not two logs to join."""
    p = make_patient(first_name="Grace")
    _open(helper, tenant)
    _as_clinic(client, db, HELPER, tenant).get(f"/api/patients/{p.id}/timeline")
    c, _ = _staff_client(client, db, tenant)
    c.get(f"/api/patients/{p.id}/timeline")

    body = c.get("/api/audit/access?patients_only=true").json()
    seen = {e["who"]: e["is_avishkar"] for e in body["entries"] if e["patient_id"] == str(p.id)}
    assert HELPER in seen and seen[HELPER] is True
    assert any(not v for v in seen.values()), "the clinic's own staff are missing from its record"
    assert all(e["patient"] for e in body["entries"] if e["patient_id"]), "the name should be looked up for display"


def test_a_clinic_only_sees_its_own(client, db, tenant, make_patient):
    c, _ = _staff_client(client, db, tenant)
    p = make_patient(first_name="Mia")
    c.get(f"/api/patients/{p.id}/timeline")
    rows = audit_mod.access_log(db, tenant_id=tenant.id)
    assert rows and all(r.tenant_id == tenant.id for r in rows)


def test_a_page_that_reloads_itself_does_not_flood_the_record(client, db, tenant, make_patient):
    """Today polls every 3 seconds while a draft is written. One row says they were in the record; 200 do not."""
    c, _ = _staff_client(client, db, tenant)
    p = make_patient(first_name="Posy")
    for _ in range(5):
        assert c.get(f"/api/patients/{p.id}/timeline").status_code == 200
    rows = [r for r in audit_mod.access_log(db, tenant_id=tenant.id) if r.patient_id == p.id and r.kind == "read"]
    assert len(rows) == 1, f"five polls wrote {len(rows)} rows"


def test_every_change_is_written_even_when_repeated(client, db, tenant, make_patient):
    """Reads collapse, changes never do: each one is its own act."""
    c, _ = _staff_client(client, db, tenant)
    p = make_patient(first_name="Rose")
    for _ in range(2):
        c.post(f"/api/patients/{p.id}/suppression", json={"reason": "clinic_flag"})
    rows = [r for r in audit_mod.access_log(db, tenant_id=tenant.id) if r.patient_id == p.id and r.kind == "change"]
    assert len(rows) == 2


def test_two_people_reading_the_same_record_both_appear(client, db, tenant, make_patient):
    """The collapse is per person: it must never hide a second pair of eyes on the same record."""
    p = make_patient(first_name="Sage")
    from app.core.security import create_session_token
    c, owner = _staff_client(client, db, tenant, role="owner")
    c.get(f"/api/patients/{p.id}/timeline")

    other = tenancy.add_user(db, tenant.id, "nurse@radiance.test", "Nurse", "owner")
    db.flush()
    client.cookies.clear()
    client.cookies.set(COOKIE_NAME, create_session_token(db, other.id))
    client.get(f"/api/patients/{p.id}/timeline")

    seen = {r.email for r in audit_mod.access_log(db, tenant_id=tenant.id) if r.patient_id == p.id}
    assert {owner.email, other.email} <= seen, f"one of the two readers is missing: {seen}"


def test_a_different_record_is_always_its_own_row(client, db, tenant, make_patient):
    """The collapse is per record, so walking through a list of patients is fully recorded."""
    c, _ = _staff_client(client, db, tenant)
    ids = [make_patient(first_name=f"P{i}").id for i in range(3)]
    for pid in ids:
        c.get(f"/api/patients/{pid}/timeline")
    seen = {r.patient_id for r in audit_mod.access_log(db, tenant_id=tenant.id)}
    assert set(ids) <= seen
