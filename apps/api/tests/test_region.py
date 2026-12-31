"""Region settings: each deployment holds one region's data."""

from datetime import date, datetime, timezone

import pytest

from app.core.config import get_settings
from app.core.holidays_fr import easter, is_holiday
from app.modules import patients, tenancy
from app.modules.outreach import unsubscribe
from app.modules.outreach.service import quiet_hours_delay, sms_footer
from app.modules.tenancy import create_tenant_with_owner


@pytest.fixture
def eu(monkeypatch):
    monkeypatch.setattr(get_settings(), "region", "eu")


def test_us_server_refuses_a_european_time_zone():
    with pytest.raises(ValueError, match="EU server"):
        tenancy.check_region_timezone("Europe/Paris")
    assert tenancy.check_region_timezone("America/Phoenix") == "America/Phoenix"


def test_us_clinic_keeps_the_old_defaults(db):
    t = create_tenant_with_owner(db, "US Clinic", "", "us-owner@example.com", "Owner")
    assert (t.timezone, tenancy.currency(t), tenancy.tenant_lang(t)) == ("America/Phoenix", "USD", "en")


def test_eu_clinic_starts_in_french_in_euros(db, eu):
    t = create_tenant_with_owner(db, "Clinique", "Paris", "eu-owner@example.com", "Owner")
    assert (t.timezone, tenancy.currency(t), tenancy.tenant_lang(t)) == ("Europe/Paris", "EUR", "fr")


def _utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_french_holidays():
    assert easter(2027) == date(2027, 3, 28)
    for day in (date(2027, 3, 29), date(2027, 5, 6), date(2027, 5, 17), date(2027, 7, 14)):
        assert is_holiday(day)
    assert not is_holiday(date(2027, 3, 30))


def test_eu_holds_marketing_texts_on_sundays_and_holidays(db, eu):
    t = create_tenant_with_owner(db, "Clinique", "Paris", "q@example.com", "Owner")
    monday_9 = _utc(2027, 1, 11, 8)  # 09:00 in Paris
    assert quiet_hours_delay(t, _utc(2027, 1, 10, 11)) == monday_9  # Sunday noon
    assert quiet_hours_delay(t, _utc(2027, 1, 9, 21)) == monday_9  # Saturday night skips Sunday
    assert quiet_hours_delay(t, _utc(2027, 3, 29, 10)) == _utc(2027, 3, 30, 7)  # Easter Monday (summer time)
    assert quiet_hours_delay(t, _utc(2027, 1, 10, 11), marketing_text=False) == _utc(2027, 1, 10, 11)


def test_us_still_texts_on_sundays(db):
    t = create_tenant_with_owner(db, "US", "", "r@example.com", "Owner")
    assert quiet_hours_delay(t, _utc(2027, 1, 10, 19)) == _utc(2027, 1, 10, 19)  # Sunday noon in Phoenix


def test_sender_name_only_on_the_eu_server(monkeypatch):
    with pytest.raises(ValueError):
        tenancy.normalize_sms_sender("Clinique")
    monkeypatch.setattr(get_settings(), "region", "eu")
    assert tenancy.normalize_sms_sender(" Clinique ") == "Clinique"
    assert tenancy.normalize_sms_sender("+33612345678") == "+33612345678"
    with pytest.raises(ValueError):
        tenancy.normalize_sms_sender("A name that is too long")


def test_sender_name_text_carries_an_unsubscribe_link(db, eu):
    t = create_tenant_with_owner(db, "Clinique", "Paris", "s@example.com", "Owner")
    t.sms_from_number = "Clinique"
    patient = patients.upsert_patient(db, t.id, "sample", "1", first_name="Léa", last_name="Test", phone="+33612345678",
                                      email=None, sms_opt_in=True)
    footer = sms_footer(t, patient.id)
    token = footer.rsplit("/", 1)[1]
    assert "/unsubscribe/" in footer
    assert unsubscribe.describe(db, token)["channel"] == "sms"
    assert unsubscribe.confirm(db, token)["already"]
    db.refresh(patient)
    assert patient.sms_opted_out_at is not None and patient.email_opted_out_at is None


def test_version_is_public_and_says_what_runs(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app

    monkeypatch.setattr(get_settings(), "app_version", "1.2.0")
    assert TestClient(create_app()).get("/api/version").json() == {"version": "1.2.0", "commit": "local", "region": "us"}
