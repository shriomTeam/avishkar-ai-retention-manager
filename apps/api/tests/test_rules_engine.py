import uuid
from decimal import Decimal

from app.modules.patients import Features
from app.modules.rules import Thresholds, assess

TH = Thresholds()


def feat(**kw) -> Features:
    base = dict(patient_id=uuid.uuid4(), visit_count=5, days_since_last_visit=30, cadence_days=60,
                consecutive_misses=0, spend_recent_180=Decimal(0), spend_prior_180=Decimal(0),
                has_future_appt=False, ltv=Decimal(1000), main_treatment="Botox")
    base.update(kw)
    return Features(**base)


def test_regular_patient_is_active():
    a = assess(feat(days_since_last_visit=40), TH)
    assert a.segment == "active"


def test_no_visits_is_new():
    assert assess(feat(visit_count=0, days_since_last_visit=None), TH).segment == "new"


def test_dormant_after_threshold():
    a = assess(feat(days_since_last_visit=100, cadence_days=40), TH)
    assert a.segment == "dormant"


def test_dormant_threshold_follows_patient_cadence():
    # Usual gap 120 days: 100 days silent is normal, not dormant.
    assert assess(feat(days_since_last_visit=100, cadence_days=120), TH).segment != "dormant"
    # 1.5 x 120 = 180 days: now dormant.
    assert assess(feat(days_since_last_visit=185, cadence_days=120), TH).segment == "dormant"


def test_booked_visit_prevents_dormant():
    assert assess(feat(days_since_last_visit=100, cadence_days=40, has_future_appt=True), TH).segment != "dormant"


def test_overdue_plus_misses_and_spend_drop_is_critical():
    a = assess(feat(days_since_last_visit=62, cadence_days=45, consecutive_misses=2,
                    spend_recent_180=Decimal(100), spend_prior_180=Decimal(900)), TH)
    assert a.segment == "at_risk" and a.level == "critical" and a.score >= 80
    assert len(a.signals) == 3  # every point of score is explained


def test_single_visit_without_rebooking_is_at_risk():
    a = assess(feat(visit_count=1, cadence_days=None, days_since_last_visit=50), TH)
    assert a.segment == "at_risk" and a.level in ("high", "watch")


def test_future_appointment_lowers_score():
    base = dict(days_since_last_visit=55, cadence_days=45, consecutive_misses=2)
    assert assess(feat(**base, has_future_appt=True), TH).score < assess(feat(**base), TH).score


def test_score_is_capped():
    a = assess(feat(days_since_last_visit=66, cadence_days=45, consecutive_misses=9,
                    spend_recent_180=Decimal(0), spend_prior_180=Decimal(500), expiring_package_days=3,
                    expiring_package_sessions=2), TH)
    assert a.score <= 100
