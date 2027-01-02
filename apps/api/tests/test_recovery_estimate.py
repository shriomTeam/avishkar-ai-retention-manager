"""The Dormant list's estimated recovery value: P(return in 90 days) x 90-day value, summed over dormant patients."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.main import create_app
from app.modules import actions, patients, reports
from app.modules.outreach import Message
from app.modules.rules import recovery
from app.modules.rules.recovery import INDUSTRIES, DormantPatient

NOW = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)
MEDSPA = INDUSTRIES["medspa"]

# The worked example in the formula doc: A Botox regular, B filler, C one visit, D monthly facials.
EXAMPLE = [DormantPatient(150, 100, 8, 400), DormantPatient(360, 120, 3, 650),
           DormantPatient(720, None, 1, 300), DormantPatient(100, 45, 10, 150)]


# --- The arithmetic -----------------------------------------------------------------------------------------------

def test_worked_example():
    e = recovery.estimate(EXAMPLE, contacted=100, recovered=24, cfg=MEDSPA, clinic_typical_visit=None)
    assert e.rate == pytest.approx(0.21)
    assert e.value == pytest.approx(341.34, abs=0.01)
    assert (round(e.low), round(e.high)) == (256, 433)


def test_no_history_uses_the_industry_rate_and_much_history_the_clinics_own():
    assert recovery.estimate(EXAMPLE, 0, 0, MEDSPA, None).rate == pytest.approx(0.15)
    assert recovery.estimate(EXAMPLE, 10, 5, MEDSPA, None).rate == pytest.approx((5 + 7.5) / 60)  # smoothed
    assert recovery.estimate(EXAMPLE, 1000, 300, MEDSPA, None).rate == pytest.approx(307.5 / 1050)
    assert recovery.estimate(EXAMPLE, 0, 0, MEDSPA, None, r0=0.3).rate == pytest.approx(0.3)  # clinic's own setting


def test_more_recovered_than_contacted_is_clamped():
    assert recovery.estimate(EXAMPLE, 5, 9, MEDSPA, None).rate == pytest.approx((5 + 7.5) / 55)


def test_the_range_stays_between_0_and_1_and_holds_the_estimate():
    for contacted, recovered in ((0, 0), (3, 3), (3, 0), (10_000, 9_990), (10_000, 1)):
        a, b = recovery.clinic_rate(contacted, recovered, 0.15)
        lo, hi = recovery.beta_quantile(0.05, a, b), recovery.beta_quantile(0.95, a, b)
        assert 0 <= lo <= a / (a + b) <= hi <= 1
        e = recovery.estimate(EXAMPLE, contacted, recovered, MEDSPA, None)
        assert e.low <= e.value <= e.high


def test_beta_percentiles_match_known_values():
    assert recovery.beta_quantile(0.5, 2, 2) == pytest.approx(0.5)
    assert recovery.beta_cdf(0.3, 2, 5) == pytest.approx(0.579825)
    assert recovery.beta_quantile(0.95, 1, 1) == pytest.approx(0.95)


def test_chances_add_up_to_the_clinic_rate_even_when_one_patient_hits_the_cap():
    p = recovery.share_out(0.5, [10, 1, 1, 1])
    assert p[0] == recovery.P_CAP
    assert sum(p) == pytest.approx(0.5 * 4)
    assert p[1] == p[2] == p[3] == pytest.approx((2 - 0.9) / 3)


def test_when_everyone_is_capped_the_total_stops_at_the_cap():
    p = recovery.share_out(0.95, [1, 2, 3])
    assert p == [recovery.P_CAP] * 3


def test_no_weight_at_all_gives_everyone_the_clinic_rate():
    assert recovery.share_out(0.2, [0, 0]) == [0.2, 0.2]


def test_long_gone_one_visit_patients_get_a_lower_chance_than_recent_regulars():
    w_regular = recovery.recency(150, 100, 0.5) * recovery.loyalty(8)
    w_gone = recovery.recency(720, 120, 0.5) * recovery.loyalty(1)
    assert w_regular > 4 * w_gone
    assert recovery.recency(80, 100, 0.5) == 1  # not yet past their usual gap


def test_a_returning_patient_makes_at_least_one_visit_and_at_most_the_cap():
    assert recovery.visits_in_horizon(120, 2) == 1  # comes back: that is one visit
    assert recovery.visits_in_horizon(60, 2) == 1.5
    assert recovery.visits_in_horizon(20, 2) == 2


def test_patients_without_a_visit_price_add_nothing_rather_than_a_guess():
    e = recovery.estimate([DormantPatient(200, 100, 2, None)], 0, 0, MEDSPA, clinic_typical_visit=None)
    assert e.value == 0
    e = recovery.estimate([DormantPatient(200, 100, 2, None)], 0, 0, MEDSPA, clinic_typical_visit=200)
    assert e.value > 0


def test_no_dormant_patients_is_zero():
    e = recovery.estimate([], 50, 10, MEDSPA, None)
    assert (e.value, e.low, e.high) == (0, 0, 0)


def test_unknown_or_dental_industry_falls_back_to_medspa():
    assert recovery.industry_defaults("dental") is MEDSPA
    assert recovery.industry_defaults(None) is MEDSPA
    assert recovery.industry_defaults("Aesthetic") is INDUSTRIES["aesthetic"]


# --- The data it reads ----------------------------------------------------------------------------------------------

def _sent(db, p, when, channel="sms", status="delivered"):
    a = actions.create_action(db, p, "reactivation", source="manual", channel=channel)
    a.status, a.sent_at = "sent", when
    db.add(Message(tenant_id=p.tenant_id, patient_id=p.id, action_id=a.id, channel=channel, direction="out", body="x",
                   provider="spy", status=status, created_at=when))
    db.flush()
    return a


def _appt(db, tenant, p, ext, start_at, status="closed", price=None, service="Botox", booked_at=None):
    return patients.upsert_appointment(db, tenant.id, "test", ext, patient_id=p.id, service_name=service,
                                       provider_name="Dr. Patel", start_at=start_at, booked_at=booked_at,
                                       status=status, price=price)


def test_history_counts_each_patient_once_and_only_delivered_outreach(db, tenant, make_patient):
    twice, failed, fresh = make_patient(), make_patient(), make_patient()
    _sent(db, twice, NOW - timedelta(days=100), "sms")
    _sent(db, twice, NOW - timedelta(days=95), "email")
    _appt(db, tenant, twice, "t1", NOW - timedelta(days=80), booked_at=NOW - timedelta(days=90), price=Decimal(300))
    _sent(db, failed, NOW - timedelta(days=100), status="failed")  # never reached them
    _sent(db, fresh, NOW - timedelta(days=5))  # its 30-day window is still open
    reports.attribute_outcomes(db, tenant.id)
    assert reports.reactivation_history(db, tenant.id, NOW) == (1, 1)


def test_typical_visit_leaves_out_one_off_procedures(db, tenant, make_patient):
    p = make_patient()
    p.segment = "dormant"
    _appt(db, tenant, p, "v1", NOW - timedelta(days=400), price=Decimal(300), service="Botox")
    _appt(db, tenant, p, "v2", NOW - timedelta(days=300), price=Decimal(500), service="Filler")
    _appt(db, tenant, p, "v3", NOW - timedelta(days=200), price=Decimal(8000), service="Breast augmentation")
    db.flush()
    vp = patients.visit_prices(db, tenant.id, "dormant", INDUSTRIES["aesthetic"].one_off)
    assert vp.per_patient[p.id] == Decimal(400)
    assert p.id in vp.one_off
    assert vp.clinic == Decimal(400)
    assert patients.visit_prices(db, tenant.id, "dormant", ()).per_patient[p.id] == Decimal(500)  # med spa: all count


@pytest.fixture
def client(db, tenant):
    owner = next(u for u in __import__("app.modules.tenancy", fromlist=["list_users"]).list_users(db, tenant.id))
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: Principal(owner.id, tenant.id, "owner", owner.email)
    return TestClient(app)


def _dormant_patient(db, tenant, make_patient):
    p = make_patient()
    _appt(db, tenant, p, "s1", datetime.now(timezone.utc) - timedelta(days=500), price=Decimal(9000), service="Facelift")
    _appt(db, tenant, p, "s2", datetime.now(timezone.utc) - timedelta(days=400), price=Decimal(350), service="Botox")
    patients.recompute_stats(db, tenant.id)
    p.segment = "dormant"
    db.flush()
    return p


def test_dormant_page_shows_the_old_estimate_until_switched(db, tenant, make_patient, client):
    _dormant_patient(db, tenant, make_patient)
    est = client.get("/api/dormant").json()["metrics"]["estimate"]
    assert est["model"] == "legacy" and "low" not in est
    assert est["value"] == pytest.approx(0.15 * (9350 / 2))  # 15% x LTV / visits, as before


def test_dormant_page_shows_the_estimate_with_its_range(db, tenant, make_patient, client):
    tenant.settings = {**(tenant.settings or {}), "industry": "aesthetic", "recovery_estimate": "new"}
    _dormant_patient(db, tenant, make_patient)
    est = client.get("/api/dormant").json()["metrics"]["estimate"]
    assert est["model"] == "new"
    assert est["rate"] == pytest.approx(0.10)  # aesthetic default, no history
    assert 0 < est["low"] <= est["value"] <= est["high"]
    assert est["value"] <= 0.9 * 350  # the facelift never counts as a typical visit


# --- Industry setting ------------------------------------------------------------------------------------------------

def _settings_body(client, **changes):
    body = {k: v for k, v in client.get("/api/settings").json().items() if k != "limits"}
    return {**body, **changes}


def test_clinic_picks_its_kind_of_practice(db, tenant, client):
    assert client.get("/api/settings").json()["industry"] == "medspa"
    r = client.put("/api/settings", json=_settings_body(client, industry="aesthetic"))
    assert r.status_code == 200 and r.json()["industry"] == "aesthetic"
    assert client.put("/api/settings", json=_settings_body(client, industry="dental")).status_code == 422


def test_dormant_after_goes_up_to_two_years(db, tenant, client):
    assert client.put("/api/settings", json=_settings_body(client, dormant_days=540)).status_code == 200
    assert client.put("/api/settings", json=_settings_body(client, dormant_days=731)).status_code == 422


# --- Weekly predictions and accuracy --------------------------------------------------------------------------------

def test_a_prediction_is_recorded_once_a_week_with_both_estimates(db, tenant, make_patient):
    from app.modules import rules

    p = _dormant_patient(db, tenant, make_patient)
    now = datetime.now(timezone.utc)
    row = rules.save_prediction(db, tenant, now)
    assert row is not None and row.dormant == 1 and row.patient_ids == [str(p.id)]
    assert float(row.legacy_value) == pytest.approx(0.15 * 9350 / 2)
    assert row.new_low <= row.new_value <= row.new_high and row.shown == "legacy"
    assert rules.save_prediction(db, tenant, now + timedelta(days=3)) is None  # same week
    assert rules.save_prediction(db, tenant, now + timedelta(days=7)) is not None


def test_accuracy_compares_each_prediction_with_completed_visits_in_the_next_90_days(db, tenant, make_patient):
    from app.modules import rules

    p = _dormant_patient(db, tenant, make_patient)
    then = datetime.now(timezone.utc) - timedelta(days=120)
    row = rules.save_prediction(db, tenant, then)
    _appt(db, tenant, p, "back", then + timedelta(days=30), price=Decimal(400), service="Botox")
    _appt(db, tenant, p, "late", then + timedelta(days=100), price=Decimal(999), service="Botox")  # after 90 days
    db.flush()

    [r] = rules.accuracy(db, tenant_ids=[tenant.id])
    assert r["complete"] and r["actual"] == {"revenue": 400.0, "returners": 1}
    assert r["error"]["legacy_value"] == pytest.approx((float(row.legacy_value) - 400) / 400)
    assert r["error"]["new_returners"] == pytest.approx(row.new_returners - 1)
    [s] = rules.accuracy_summary([r])
    assert s["industry"] == "medspa" and s["predictions"] == 1
    assert s["legacy_value_error"] == pytest.approx(abs(r["error"]["legacy_value"]))


def test_an_unfinished_window_shows_results_so_far_and_no_error(db, tenant, make_patient):
    from app.modules import rules

    _dormant_patient(db, tenant, make_patient)
    rules.save_prediction(db, tenant, datetime.now(timezone.utc) - timedelta(days=10))
    [r] = rules.accuracy(db, tenant_ids=[tenant.id])
    assert not r["complete"] and r["days_elapsed"] == 10 and r["error"]["new_value"] is None
    assert rules.accuracy_summary([r]) == []


def test_platform_admin_switches_a_clinic_and_sees_the_accuracy_view(db, tenant):
    from app.core.security import ADMIN_COOKIE_NAME, create_admin_token
    from app.main import app

    app.dependency_overrides[get_db] = lambda: db
    try:
        web = TestClient(app)
        assert web.get("/api/admin/recovery-accuracy").status_code == 401
        web.cookies.set(ADMIN_COOKIE_NAME, create_admin_token(db, "admin@example.com"))
        r = web.post(f"/api/admin/clinics/{tenant.id}/recovery-estimate", json={"model": "new"})
        assert r.status_code == 200 and r.json()["shown"] == "new"
        assert web.post(f"/api/admin/clinics/{tenant.id}/recovery-estimate", json={"model": "x"}).status_code == 422
        data = web.get("/api/admin/recovery-accuracy").json()
        assert next(c for c in data["clinics"] if c["id"] == str(tenant.id))["shown"] == "new"
    finally:
        app.dependency_overrides.clear()
