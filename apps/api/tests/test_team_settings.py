"""Team rules, clinic settings and sync status."""

from datetime import datetime, timedelta, timezone

import pytest

from app.modules import tenancy
from app.modules.connectors import Connection, begin_sync, is_syncing, mark_synced, sync_state


def _owner(db, tenant):
    return next(u for u in tenancy.list_users(db, tenant.id) if u.role == "owner")


def test_cannot_remove_the_last_owner_or_yourself(db, tenant):
    owner = _owner(db, tenant)
    staff = tenancy.add_user(db, tenant.id, "staff1@example.com", "S", "staff")
    with pytest.raises(tenancy.TeamError):
        tenancy.remove_user(db, tenant.id, owner.id, acting_user_id=owner.id)  # self
    with pytest.raises(tenancy.TeamError):
        tenancy.remove_user(db, tenant.id, owner.id, acting_user_id=staff.id)  # last owner
    with pytest.raises(tenancy.TeamError):
        tenancy.change_role(db, tenant.id, owner.id, "staff")  # last owner cannot step down


def test_owner_can_remove_staff_and_promote(db, tenant):
    owner = _owner(db, tenant)
    staff = tenancy.add_user(db, tenant.id, "staff2@example.com", "S", "staff")
    tenancy.change_role(db, tenant.id, staff.id, "owner")
    tenancy.remove_user(db, tenant.id, staff.id, acting_user_id=owner.id)
    assert [u.email for u in tenancy.list_users(db, tenant.id)] == [owner.email]


def test_cannot_touch_users_of_another_clinic(db, tenant):
    other = tenancy.create_tenant_with_owner(db, "Other", "", "other-owner@example.com", "O")
    victim = _owner(db, other)
    mine = _owner(db, tenant)
    with pytest.raises(LookupError):
        tenancy.remove_user(db, tenant.id, victim.id, acting_user_id=mine.id)
    with pytest.raises(LookupError):
        tenancy.change_role(db, tenant.id, victim.id, "staff")


def test_settings_update_reports_changes_and_keeps_other_keys(db, tenant):
    tenant.settings = {"dormant_days": 90}
    changed = tenancy.update_settings(
        db, tenant, name=tenant.name, location=tenant.location, timezone="America/Chicago",
        sms_from_number=tenant.sms_from_number, hipaa_baa_signed_at=None,
        rules={"dormant_days": 90, "today_digest_size": 12})
    assert set(changed) == {"timezone", "today_digest_size"}
    assert tenancy.read_settings(tenant)["dormant_days"] == 90
    assert tenancy.read_settings(tenant)["today_digest_size"] == 12


def test_tenant_setting_changes_the_rules(db, tenant):
    from app.modules.rules.service import thresholds_for  # rules reads the clinic's own settings

    tenant.settings = {"dormant_days": 120}
    assert thresholds_for(tenant).dormant_days == 120


def _conn(db, tenant):
    c = Connection(tenant_id=tenant.id, provider="zenoti", api_key_enc="x", center_id="c")
    db.add(c)
    db.flush()
    return c


def test_sync_state_flow(db, tenant):
    c = _conn(db, tenant)
    assert sync_state(c)["state"] == "never"
    assert begin_sync(c) is True
    assert is_syncing(c) and sync_state(c)["state"] == "running"
    assert begin_sync(c) is False  # no parallel syncs
    mark_synced(c, stats={"guests": 5})
    assert sync_state(c)["state"] == "ok" and sync_state(c)["stats"] == {"guests": 5}
    begin_sync(c)
    mark_synced(c, error="Zenoti rejected the API key")
    s = sync_state(c)
    assert s["state"] == "error" and "API key" in s["error"]


def test_dead_sync_is_not_running_forever(db, tenant):
    c = _conn(db, tenant)
    c.sync_started_at = datetime.now(timezone.utc) - timedelta(hours=3)
    assert not is_syncing(c) and begin_sync(c) is True
