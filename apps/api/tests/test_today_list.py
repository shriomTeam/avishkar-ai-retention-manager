"""The Today list: one score (Value + Timing + Urgency) and how the list is kept from day to day."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.modules import actions, patients, rules
from app.modules.actions.service import mark_called
from app.modules.patients import Features
from app.modules.rules import priority, spend_percentiles

D0 = datetime(2026, 11, 2, 17, 0, tzinfo=timezone.utc)  # 10:00 in Phoenix, so one clinic day is one UTC day here


def feats(**kw) -> Features:
    base = dict(patient_id=None, visit_count=3, days_since_last_visit=100, cadence_days=0, consecutive_misses=0,
                spend_recent_180=Decimal(0), spend_prior_180=Decimal(0), has_future_appt=False, ltv=Decimal(500),
                main_treatment="Botox")
    base.update(kw)
    return Features(**base)


# ---------- the score ----------

def test_score_top_spender_100_days_overdue():
    # 0.9 x 35 = 31.5, timing 35, no urgency: 66.5 rounds to 67
    assert priority(feats(days_since_last_visit=145, cadence_days=45), 0.9).score == 67


def test_score_package_ends_in_5_days_not_overdue():
    # 0.4 x 35 = 14, no timing, package urgency 30
    p = priority(feats(days_since_last_visit=10, cadence_days=45, expiring_package_days=5), 0.4)
    assert p.score == 44 and p.reason == "Package ends in 5 days"


def test_score_20_days_overdue():
    # 0.6 x 35 = 21, timing 35 x 20/90 = 7.78: 28.78 rounds to 29
    assert priority(feats(days_since_last_visit=65, cadence_days=45), 0.6).score == 29


@pytest.mark.parametrize("overdue,points", [(0, 0), (-5, 0), (1, 35 / 90), (45, 17.5), (90, 35), (150, 35), (180, 35),
                                            (272.5, 22.5), (365, 10), (366, 10), (900, 10)])
def test_timing_curve(overdue, points):
    from app.modules.rules.engine import timing_points
    assert timing_points(overdue) == pytest.approx(points)


def test_urgency_is_the_highest_one_only():
    f = dict(days_since_last_visit=10, cadence_days=45)
    assert priority(feats(**f, expiring_package_days=7, consecutive_misses=1), 0).score == 30
    assert priority(feats(**f, expiring_package_days=8, consecutive_misses=1), 0).score == 20
    assert priority(feats(**f, expiring_package_days=14), 0).score == 20
    assert priority(feats(**f, expiring_package_days=0), 0).score == 30  # ends today still counts
    assert priority(feats(**f, consecutive_misses=2), 0).score == 15


def test_a_package_that_already_ended_gives_nothing():
    # the feature reader leaves expiring_package_days empty for an expired package
    assert priority(feats(days_since_last_visit=10, cadence_days=45, expiring_package_days=None), 0.9) is None


def test_who_is_left_off_the_list():
    assert priority(feats(has_future_appt=True), 0.9) is None               # already booked
    assert priority(feats(days_since_last_visit=20, cadence_days=45), 0.9) is None  # nothing to act on
    assert priority(feats(visit_count=0, days_since_last_visit=None), 0.9) is None
    assert priority(feats(days_since_last_visit=420, cadence_days=45), 0.5).score == 28  # 17.5 + 10; over a year is included


def test_one_visit_uses_a_60_day_gap():
    assert priority(feats(visit_count=1, cadence_days=None, days_since_last_visit=60), 0.5) is None
    assert priority(feats(visit_count=1, cadence_days=None, days_since_last_visit=70), 0.0).timing == pytest.approx(35 * 10 / 90)


def test_zero_spend_gets_no_value_points():
    assert priority(feats(ltv=Decimal(0), days_since_last_visit=145, cadence_days=45), 0.8).value == 0


def test_reason_names_the_biggest_spenders_and_the_delay():
    assert priority(feats(days_since_last_visit=145, cadence_days=45), 0.95).reason == "Top spender, 100 days overdue"
    assert priority(feats(days_since_last_visit=145, cadence_days=45), 0.75).reason == "High spender, 100 days overdue"
    assert priority(feats(days_since_last_visit=145, cadence_days=45), 0.2).reason == "100 days overdue"
    assert priority(feats(days_since_last_visit=10, cadence_days=45, consecutive_misses=1), 0).reason == "Missed last appointment"


def test_percentiles():
    a, b, c, d, e = "abcde"
    pct = spend_percentiles({a: Decimal(0), b: Decimal(100), c: Decimal(100), d: Decimal(300), e: Decimal(500)})
    assert pct[a] == 0 and pct[b] == pct[c] == 0.25 and pct[d] == 0.75 and pct[e] == 1.0  # equal spend, equal rank
    assert spend_percentiles({a: Decimal(80)}) == {a: 1.0}   # one patient: no divide by zero
    assert spend_percentiles({a: Decimal(0)}) == {a: 0.0}
    assert spend_percentiles({}) == {}


# ---------- the list from day to day ----------

def _patient(db, tenant, make_patient, last_days_ago, price, now=D0, **kw):
    p = make_patient(**kw)
    when = now - timedelta(days=last_days_ago)
    patients.upsert_appointment(db, tenant.id, "test", f"{p.external_id}-v", patient_id=p.id, service_name="Botox",
                                start_at=when, booked_at=when - timedelta(days=7), status="closed", price=Decimal(price))
    return p


def _crowd(db, tenant, make_patient, n, size, now=D0, first_price=100):
    tenant.settings = {"today_digest_size": size}
    out = [_patient(db, tenant, make_patient, 150, first_price + 10 * i, now) for i in range(n)]
    patients.recompute_stats(db, tenant.id, now)
    return out


def _run(db, tenant, when):
    patients.recompute_stats(db, tenant.id, when)
    created = rules.run_rules(db, tenant, when)
    _ready(db, tenant)  # the AI drafts are written
    return created


def _listed(db, tenant):
    q = select(actions.Action).where(actions.Action.tenant_id == tenant.id, actions.Action.kind == "outreach",
                                     actions.Action.status.in_(("pending_ai", "awaiting_approval")))
    return {a.patient_id: a for a in db.scalars(q)}


def _ready(db, tenant):
    """The AI has written the drafts: cards can be approved or skipped."""
    for a in _listed(db, tenant).values():
        a.status, a.draft_body = "awaiting_approval", a.draft_body or "Hello"


def _contact(db, a, when):
    a.status, a.sent_at, a.approved_at = "sent", when, when


def test_first_day_fills_the_list_with_the_highest_scores(db, tenant, make_patient):
    people = _crowd(db, tenant, make_patient, 15, size=10)
    _run(db, tenant, D0)
    listed = _listed(db, tenant)
    assert len(listed) == 10
    top10 = {p.id for p in people[5:]}  # the 10 who spent the most
    assert set(listed) == top10
    assert all(a.score and a.reason for a in listed.values())


def test_next_day_keeps_uncontacted_and_fills_freed_places(db, tenant, make_patient):
    _crowd(db, tenant, make_patient, 20, size=10)
    _run(db, tenant, D0)
    day1 = _listed(db, tenant)
    contacted = sorted(day1.values(), key=lambda a: -a.score)[:6]
    for a in contacted:
        _contact(db, a, D0 + timedelta(hours=1))
    carried = {a.patient_id for a in day1.values()} - {a.patient_id for a in contacted}

    _run(db, tenant, D0 + timedelta(days=1))
    day2 = _listed(db, tenant)
    assert len(day2) == 10
    assert carried <= set(day2) and len(carried) == 4
    assert len(set(day2) - carried) == 6
    assert not ({a.patient_id for a in contacted} & set(day2))  # contacted patients are not on the list again


def test_refreshing_the_same_day_changes_nobody_except_those_who_left(db, tenant, make_patient):
    _crowd(db, tenant, make_patient, 20, size=10)
    _run(db, tenant, D0)
    before = _listed(db, tenant)
    _run(db, tenant, D0 + timedelta(hours=3))
    assert set(_listed(db, tenant)) == set(before)

    gone = list(before.values())[:3]
    _contact(db, gone[0], D0 + timedelta(hours=4))
    actions.skip(db, tenant.id, gone[1].id, "staff@example.com", "other")
    patients.upsert_appointment(db, tenant.id, "test", "booked-now", patient_id=gone[2].patient_id, service_name="Botox",
                                start_at=D0 + timedelta(days=5), booked_at=D0, status="booked")
    _run(db, tenant, D0 + timedelta(hours=5))
    now_listed = set(_listed(db, tenant))
    assert now_listed == set(before) - {a.patient_id for a in gone}  # nobody new joins until tomorrow


def test_an_empty_or_short_list_can_be_filled_later_the_same_day(db, tenant, make_patient):
    tenant.settings = {"today_digest_size": 6}
    for i in range(2):
        _patient(db, tenant, make_patient, 150, 100 + i)
    _run(db, tenant, D0)
    assert len(_listed(db, tenant)) == 2
    for i in range(6):  # an import brings more patients later the same day
        _patient(db, tenant, make_patient, 150, 300 + i)
    _run(db, tenant, D0 + timedelta(hours=2))
    assert len(_listed(db, tenant)) == 6


def test_an_empty_clinic_does_not_lock_the_day(db, tenant, make_patient):
    tenant.settings = {"today_digest_size": 4}
    _run(db, tenant, D0)
    assert _listed(db, tenant) == {}
    for i in range(4):
        _patient(db, tenant, make_patient, 150, 100 + i)
    _run(db, tenant, D0 + timedelta(hours=1))
    assert len(_listed(db, tenant)) == 4


def test_carried_over_patient_who_booked_or_visited_is_removed(db, tenant, make_patient):
    _crowd(db, tenant, make_patient, 6, size=4)
    _run(db, tenant, D0)
    listed = _listed(db, tenant)
    a, b = list(listed.values())[:2]
    patients.upsert_appointment(db, tenant.id, "test", "future", patient_id=a.patient_id, service_name="Botox",
                                start_at=D0 + timedelta(days=9), booked_at=D0 + timedelta(hours=20), status="booked")
    patients.upsert_appointment(db, tenant.id, "test", "visit", patient_id=b.patient_id, service_name="Botox",
                                start_at=D0 + timedelta(hours=30), booked_at=D0, status="closed", price=Decimal(90))
    _run(db, tenant, D0 + timedelta(days=2))
    day2 = _listed(db, tenant)
    assert a.patient_id not in day2 and b.patient_id not in day2 and len(day2) == 4
    db.refresh(a), db.refresh(b)
    assert a.status == b.status == "withdrawn"


def test_contacted_without_a_booking_returns_after_14_days_but_not_before(db, tenant, make_patient):
    tenant.settings = {"today_digest_size": 1}
    p = _patient(db, tenant, make_patient, 150, 500)
    _run(db, tenant, D0)
    a = _listed(db, tenant)[p.id]
    _contact(db, a, D0 + timedelta(hours=1))
    _run(db, tenant, D0 + timedelta(days=8))
    assert _listed(db, tenant) == {}
    _run(db, tenant, D0 + timedelta(days=16))
    assert p.id in _listed(db, tenant)


def test_contacted_patient_who_books_moves_to_booked(db, tenant, make_patient):
    p = _crowd(db, tenant, make_patient, 1, size=3)[0]
    _run(db, tenant, D0)
    a = _listed(db, tenant)[p.id]
    _contact(db, a, D0 + timedelta(hours=1))
    patients.upsert_appointment(db, tenant.id, "test", "after", patient_id=p.id, service_name="Botox",
                                start_at=D0 + timedelta(days=7), booked_at=D0 + timedelta(days=1), status="booked")
    _run(db, tenant, D0 + timedelta(days=1))
    db.refresh(a)
    assert a.booked_at is not None and p.id not in _listed(db, tenant)


def test_skipped_patient_needs_a_reason_and_stays_away_until_restored(db, tenant, make_patient):
    tenant.settings = {"today_digest_size": 1}
    p = _patient(db, tenant, make_patient, 150, 500)
    _run(db, tenant, D0)
    a = _listed(db, tenant)[p.id]
    with pytest.raises(actions.ActionError):
        actions.skip(db, tenant.id, a.id, "staff@example.com")
    actions.skip(db, tenant.id, a.id, "staff@example.com", "not_interested")
    _run(db, tenant, D0 + timedelta(days=40))
    assert _listed(db, tenant) == {}
    actions.restore(db, tenant.id, a.id, "staff@example.com")
    _run(db, tenant, D0 + timedelta(days=41))
    assert p.id in _listed(db, tenant)


def test_call_outcomes(db, tenant, make_patient):
    p = _patient(db, tenant, make_patient, 150, 500, sms_opt_in=False, email_opt_in=False)
    _run(db, tenant, D0)
    a = _listed(db, tenant)[p.id]
    assert a.channel == "call"
    mark_called(db, tenant.id, a.id, "u@example.com", "no_answer")
    assert a.status == "awaiting_approval" and a.attempts == 1 and a.attempted_at  # stays on Today, shows the try
    mark_called(db, tenant.id, a.id, "u@example.com", "left_voicemail")
    assert a.status == "done" and a.sent_at  # contacted
    _run(db, tenant, D0 + timedelta(days=1))
    assert p.id not in _listed(db, tenant)


@pytest.mark.parametrize("outcome", ["wrong_number", "not_interested"])
def test_wrong_number_or_not_interested_goes_to_skipped(db, tenant, make_patient, outcome):
    p = _patient(db, tenant, make_patient, 150, 500, sms_opt_in=False, email_opt_in=False)
    _run(db, tenant, D0)
    a = _listed(db, tenant)[p.id]
    mark_called(db, tenant.id, a.id, "u@example.com", outcome)
    assert a.status == "skipped" and a.skip_reason == outcome
    assert p.id in actions.skipped_patients(db, tenant.id)


def test_a_blocked_send_keeps_the_card_on_today_with_the_error(db, tenant, make_patient):
    p = _patient(db, tenant, make_patient, 150, 500)
    _run(db, tenant, D0)
    a = _listed(db, tenant)[p.id]
    a.status = "approved"
    actions.mark_blocked(db, a, "frequency_limit")
    assert a.status == "awaiting_approval" and a.block_reason == "frequency_limit"
    a.status = "approved"
    actions.mark_failed(db, a, "provider refused")
    assert a.status == "awaiting_approval" and a.block_reason == "provider refused"
    # and it can be approved again: the outbox row is reused, not duplicated
    a.status = "awaiting_approval"
    actions.approve(db, tenant.id, a.id, "u@example.com", body="Hello, how are you?")
    a.status = "blocked"  # the send ran and was blocked once more
    actions.mark_blocked(db, a, "frequency_limit")
    actions.approve(db, tenant.id, a.id, "u@example.com")
    rows = list(db.scalars(select(actions.Outbox).where(actions.Outbox.action_id == a.id)))
    assert len(rows) == 1 and rows[0].status == "pending"


def test_untouched_old_style_cards_are_withdrawn_but_history_stays(db, tenant, make_patient):
    p1, p2, p3 = make_patient(), make_patient(), make_patient()
    open_old = actions.create_action(db, p1, "reactivation", priority=80, channel="sms")
    sent_old = actions.create_action(db, p2, "recall", priority=80, channel="sms")
    sent_old.status = "sent"
    manual = actions.create_action(db, p3, "reactivation", priority=100, channel="sms", source="manual")
    _run(db, tenant, D0)
    db.refresh(open_old), db.refresh(sent_old), db.refresh(manual)
    assert open_old.status == "withdrawn" and sent_old.status == "sent" and manual.status == "pending_ai"


def test_growth_and_upsell_keep_a_place_inside_the_list_size(db, tenant, make_patient):
    tenant.settings = {"today_digest_size": 3, "review_url": "https://g.page/r/example"}
    loyal = make_patient()
    for i in range(4):
        when = D0 - timedelta(days=4 + 40 * i)
        patients.upsert_appointment(db, tenant.id, "test", f"{loyal.external_id}-{i}", patient_id=loyal.id, service_name="Botox",
                                    start_at=when, booked_at=when - timedelta(days=7), status="closed", price=Decimal(450))
    for i in range(6):
        _patient(db, tenant, make_patient, 150, 100 + 10 * i)
    _run(db, tenant, D0)
    assert len(_listed(db, tenant)) == 2  # 3 places, one is kept for the review request
    kinds = {a.kind for a in db.scalars(select(actions.Action).where(actions.Action.tenant_id == tenant.id))}
    assert "review_request" in kinds


def test_today_endpoint_lists_cards_with_score_and_reason_and_fills_on_first_open(db, tenant, make_patient):
    from fastapi.testclient import TestClient

    from app.core.db import get_db
    from app.core.security import Principal, current_principal, require_owner
    from app.main import create_app
    from app.modules.tenancy import list_users

    now = datetime.now(timezone.utc)
    p = _patient(db, tenant, make_patient, 150, 500, now=now)
    patients.recompute_stats(db, tenant.id, now)
    owner = list_users(db, tenant.id)[0]
    principal = Principal(owner.id, tenant.id, "owner", owner.email)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: principal
    app.dependency_overrides[require_owner] = lambda: principal
    c = TestClient(app)

    r = c.get("/api/today").json()  # first open on a new day fills the list
    assert r["counts"]["today"] == 1 and r["cards"][0]["patient"]["id"] == str(p.id)
    assert r["cards"][0]["score"] and "overdue" in r["cards"][0]["reason"]
    assert set(r["counts"]) == {"today", "contacted", "booked", "skipped"}
    _ready(db, tenant)
    a = _listed(db, tenant)[p.id]
    assert c.post(f"/api/actions/{a.id}/skip", json={}).status_code == 409  # a reason is required
    assert c.post(f"/api/actions/{a.id}/skip", json={"reason": "wrong_number"}).status_code == 200
    r = c.get("/api/today?view=skipped").json()
    assert r["counts"]["skipped"] == 1 and r["cards"][0]["skip_reason"] == "wrong_number"
    assert c.post(f"/api/actions/{a.id}/restore").status_code == 200
    assert c.get("/api/today?view=skipped").json()["counts"]["skipped"] == 0


# ---------- "Dormant after (days)": who is allowed on the list at all ----------

def _visits(db, tenant, make_patient, days_ago: list[int], price=400, now=D0, **kw):
    """A patient with one closed visit per entry in days_ago, so they have a usual gap as well as a last visit."""
    p = make_patient(**kw)
    for i, d in enumerate(days_ago):
        when = now - timedelta(days=d)
        patients.upsert_appointment(db, tenant.id, "test", f"{p.external_id}-{i}", patient_id=p.id,
                                    service_name="Botox", start_at=when, booked_at=when - timedelta(days=7),
                                    status="closed", price=Decimal(price))
    return p


@pytest.fixture
def client(db, tenant):
    from fastapi.testclient import TestClient

    from app.core.db import get_db
    from app.core.security import Principal, current_principal, require_owner
    from app.main import create_app
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    principal = Principal(owner.id, tenant.id, "owner", owner.email)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: principal
    app.dependency_overrides[require_owner] = lambda: principal
    return TestClient(app)


def test_a_patient_who_visited_more_recently_than_the_setting_has_no_score():
    f = feats(days_since_last_visit=35, cadence_days=20)
    assert priority(f, 0.9) is not None             # overdue on their own usual gap
    assert priority(f, 0.9, 60) is None             # but 35 days is short of "Dormant after (days)"
    assert priority(feats(days_since_last_visit=60, cadence_days=20), 0.9, 60) is not None  # the day it is reached


def test_only_patients_dormant_long_enough_reach_the_list(db, tenant, make_patient):
    tenant.settings = {"today_digest_size": 10, "dormant_days": 60}
    recent = _visits(db, tenant, make_patient, [35, 55, 75, 95])  # 35 days since the last visit, usual gap 20
    on_the_day = _visits(db, tenant, make_patient, [60, 80, 100])  # exactly the setting
    away = _visits(db, tenant, make_patient, [120, 140, 160])
    _run(db, tenant, D0)
    assert set(_listed(db, tenant)) == {on_the_day.id, away.id}
    assert recent.id not in _listed(db, tenant)


def test_raising_the_setting_takes_a_card_off_the_list(db, tenant, make_patient):
    tenant.settings = {"today_digest_size": 10, "dormant_days": 60}
    p = _visits(db, tenant, make_patient, [70, 90, 110])
    _run(db, tenant, D0)
    assert set(_listed(db, tenant)) == {p.id}

    tenant.settings = {"today_digest_size": 10, "dormant_days": 90}  # the clinic waits longer before reaching out
    _run(db, tenant, D0 + timedelta(hours=2))
    assert _listed(db, tenant) == {}


def test_the_today_view_follows_the_setting_before_the_rules_run_again(client, db, tenant, make_patient):
    now = datetime.now(timezone.utc)
    tenant.settings = {"today_digest_size": 10, "dormant_days": 60}
    p = _visits(db, tenant, make_patient, [70, 90, 110], now=now)
    patients.recompute_stats(db, tenant.id, now)
    rules.run_rules(db, tenant, now)
    _ready(db, tenant)
    assert [c["patient"]["id"] for c in client.get("/api/today").json()["cards"]] == [str(p.id)]

    tenant.settings = {"today_digest_size": 10, "dormant_days": 90}
    body = client.get("/api/today").json()  # the same day, so the rules do not run again
    assert body["cards"] == [] and body["counts"]["today"] == 0
