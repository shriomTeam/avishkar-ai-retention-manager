"""Uploading a poorer file again must not erase what an earlier file told us. Synthetic data only."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import orchestration
from app.modules import patients


def _up(db, tenant, text, consent=False):
    return orchestration.import_client_file(db, tenant, "csv", "auto", text.encode(), filename="f.csv",
                                            consent=consent, user_email="owner@example.com")


def _patient(db, tenant, ext="1"):
    p = patients.find_patient_by_external(db, tenant.id, "csv", ext)
    db.refresh(p)
    return p


def _appt(db, tenant, ext="A1"):
    a = patients.find_appointment_by_external(db, tenant.id, "csv", ext)
    db.refresh(a)
    return a


FULL = "Client ID,First Name,Last Name,Email,Phone,SMS consent,Email consent\n1,Test,Person,t@example.com,+16025550100,yes,yes\n"


@pytest.mark.parametrize("poorer", [
    "Client ID,First Name,Last Name,Email,Phone\n1,,,,\n",             # blank cells
    "Client ID,First Name\n1,Test\n",                                  # columns gone
    "Client ID,Date,Service,SMS consent\n1,2026-01-10,Facial,yes\n",   # visits file with consent, no contact columns
    "Client ID,First Name,Phone\n1,Test,not a number\n",
])
def test_blank_or_absent_values_keep_what_is_stored(db, tenant, poorer):
    _up(db, tenant, FULL)
    _up(db, tenant, poorer)
    p = _patient(db, tenant)
    assert (p.first_name, p.last_name, p.email, p.phone) == ("Test", "Person", "t@example.com", "+16025550100")
    assert p.sms_opt_in and p.email_opt_in


def test_new_values_still_replace_old_ones(db, tenant):
    _up(db, tenant, FULL)
    _up(db, tenant, "Client ID,Email,Phone,SMS consent\n1,new@example.com,+16025550111,no\n")
    p = _patient(db, tenant)
    assert (p.email, p.phone, p.sms_opt_in, p.email_opt_in) == ("new@example.com", "+16025550111", False, True)


def test_consent_tick_does_not_change_known_clients(db, tenant):
    """Both upload paths: column names (ingest_csv) and Nurture's column matching."""
    _up(db, tenant, "Client ID,Email,Email consent\n1,t@example.com,no\n")
    _up(db, tenant, "Client ID,Email\n1,t@example.com\n", consent=True)
    assert _patient(db, tenant).email_opt_in is False


def test_visit_details_survive_a_poorer_file(db, tenant):
    _up(db, tenant, "Client ID,Appointment ID,Date,Service,Provider,Booked On,Price,Status\n"
                    "1,A1,2026-03-10,Facial,Dr Test,2026-02-01,90,cancelled\n")
    _up(db, tenant, "Client ID,Appointment ID,Date\n1,A1,2026-03-10\n")
    a = _appt(db, tenant)
    assert (a.service_name, a.provider_name, a.price, a.status) == ("Facial", "Dr Test", Decimal("90"), "cancelled")
    assert a.booked_at is not None


def test_a_past_booking_becomes_a_visit_when_the_next_export_has_no_status(db, tenant):
    day = (datetime.now(timezone.utc) - timedelta(days=3)).date()
    _up(db, tenant, f"Client ID,Appointment ID,Date,Service,Status\n1,A1,{day},Facial,booked\n")
    _up(db, tenant, f"Client ID,Appointment ID,Date,Service\n1,A1,{day},Facial\n")
    assert _appt(db, tenant).status == "closed"


def test_sale_keeps_its_client_when_a_later_file_omits_them(db, tenant):
    _up(db, tenant, "Invoice ID,Sale Date,Amount,Item Name,Client ID\nS1,2026-03-10,90,Facial,1\n")
    _up(db, tenant, "Invoice ID,Sale Date,Amount,Item Name\nS1,2026-03-10,90,Facial\n")
    assert db.scalar(select(patients.Sale.patient_id).where(patients.Sale.external_id == "S1")) is not None


def test_first_seen_is_set_once(db, tenant):
    row = "Client ID,Appointment ID,Date,Service\n1,A1,2026-03-10,Facial\n"
    _up(db, tenant, row)
    first = _appt(db, tenant).first_seen_at
    _up(db, tenant, row)
    assert first is not None and _appt(db, tenant).first_seen_at == first


def test_consent_tick_does_not_change_known_clients_in_a_column_matched_file(db, tenant):
    from app.modules import nurture

    _up(db, tenant, "Client ID,Email,Email consent\n1,t@example.com,no\n")
    nurture.import_file(db, tenant, b"Client ID,Treatment,Visit\n1,Facial,2026-01-10\n", "v.csv", sheet=None,
                        mapping={"client_id": "Client ID", "service": "Treatment", "visit_date": "Visit"},
                        consent=True, user_email="owner@example.com")
    assert _patient(db, tenant).email_opt_in is False
