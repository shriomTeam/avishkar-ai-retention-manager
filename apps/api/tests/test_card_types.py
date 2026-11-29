"""Badges show urgency. Growth and Upsell cards come from their own rules."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.modules import actions, patients, rules
from app.modules.actions.service import approve, mark_called, urgency

NOW = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)


def test_urgency_badge_from_priority():
    assert urgency(95) == ("critical", "Critical")
    assert urgency(80) == ("critical", "Critical")
    assert urgency(75) == ("high", "High")
    assert urgency(59) == ("watch", "Watch")


def _regular(db, tenant, make_patient, *, last_days_ago, visits=4, future_in=None, **kw):
    p = make_patient(**kw)
    for i in range(visits):
        when = NOW - timedelta(days=last_days_ago + 40 * i)
        patients.upsert_appointment(db, tenant.id, "test", f"{p.external_id}-{i}", patient_id=p.id, service_name="Botox",
                                    provider_name="Dr. Patel", start_at=when, booked_at=when - timedelta(days=7),
                                    status="closed", price=Decimal("450"))
    if future_in is not None:
        patients.upsert_appointment(db, tenant.id, "test", f"{p.external_id}-f", patient_id=p.id, service_name="Botox",
                                    start_at=NOW + timedelta(days=future_in), booked_at=NOW - timedelta(days=1), status="booked")
    patients.recompute_stats(db, tenant.id, NOW)
    return p


def _kinds(db, tenant):
    from sqlalchemy import select
    return {a.kind: a for a in db.scalars(select(actions.Action).where(actions.Action.tenant_id == tenant.id))}


def test_review_request_needs_a_review_link(db, tenant, make_patient):
    _regular(db, tenant, make_patient, last_days_ago=4)
    rules.run_rules(db, tenant, NOW)
    assert "review_request" not in _kinds(db, tenant)  # no link in Settings: no Growth card

    tenant.settings = {"review_url": "https://g.page/r/example"}
    rules.run_rules(db, tenant, NOW)
    a = _kinds(db, tenant)["review_request"]
    assert (a.variant, a.badge_type, a.badge_label) == ("growth", "growth", "Growth")


def test_upsell_for_regular_without_membership_with_a_visit_booked(db, tenant, make_patient):
    _regular(db, tenant, make_patient, last_days_ago=35, future_in=5)
    rules.run_rules(db, tenant, NOW)
    a = _kinds(db, tenant)["membership_upsell"]
    assert (a.variant, a.badge_label, a.channel) == ("upsell", "Upsell", "in_person")


def test_no_upsell_when_member_or_no_visit_booked(db, tenant, make_patient):
    from app.modules.patients import upsert_package

    p = _regular(db, tenant, make_patient, last_days_ago=35, future_in=5)
    upsert_package(db, tenant.id, "test", "m1", patient_id=p.id, kind="membership", name="Gold", sessions_remaining=0,
                   expires_at=NOW + timedelta(days=200), active=True)
    _regular(db, tenant, make_patient, last_days_ago=35)  # no booked visit
    rules.run_rules(db, tenant, NOW)
    assert "membership_upsell" not in _kinds(db, tenant)


def test_in_person_task_is_flagged_not_sent(db, tenant, make_patient):
    import pytest

    p = make_patient()
    a = actions.create_action(db, p, "membership_upsell", channel="in_person", variant="upsell",
                              badge_type="upsell", badge_label="Upsell", priority=55)
    actions.apply_draft(db, a, action_text="Membership pitch", body="Regular for Botox", subject=None,
                        call_script="Mention membership", sentiment=None, channel=None, model="t", fallback=False)
    with pytest.raises(actions.ActionError):
        approve(db, tenant.id, a.id, "staff@example.com")  # cannot be sent
    mark_called(db, tenant.id, a.id, "staff@example.com", "flagged")
    assert a.status == "done" and a.call_outcome == "flagged"
