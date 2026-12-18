"""One file is enough to find dormant patients: the file type is detected from its columns, a visits export that
carries client details creates the clients, and a clients list with a "last visit" column stands in for the history."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.modules import patients, rules, sync
from app.modules.connectors import read_csv
from app.modules.connectors.csv_ingest import GenericCsvIngestor


def dormant_names(db, tenant):
    rules.run_rules(db, tenant)  # the segments are set by the rules, which the Dormant page's "Run rules" button starts
    rows, _ = patients.query_segment(db, tenant.id, "dormant")
    return {p.full_name: p for p in rows}


def day(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%Y-%m-%d")


def test_detect_from_columns():
    d = lambda csv: GenericCsvIngestor("UTC").detect(read_csv(csv.encode())[0])  # noqa: E731
    assert d("Guest Id,First Name,Email\n1,A,a@example.com\n") == "client"
    assert d("Guest Id,Start Time,Service\n1,2026-01-01,Botox\n") == "appointment"
    assert d("Guest Id,First Name,Email,Start Time\n1,A,a@example.com,2026-01-01\n") == "appointment"
    assert d("Invoice No,Sale Date,Item Name,Qty,Total\nI1,2026-01-01,Botox,1,300\n") == "sale"
    assert d("Prénom;Nom;Courriel;Dernière visite\nA;B;a@example.com;01/01/2026\n".replace(";", ",")) == "client"


def test_a_visits_file_alone_gives_dormant_patients_with_names_and_consent(db, tenant):
    data = (f"Appointment Id,Guest Id,First Name,Last Name,Email,Receive Marketing Email,Start Time,Service,Status,Price\n"
            f"a1,g1,Ana,Old,ana@example.com,Yes,{day(200)},Botox,Closed,300\n"
            f"a2,g2,Ben,Recent,ben@example.com,Yes,{day(10)},Filler,Closed,500\n").encode()
    r = sync.ingest_csv(db, tenant.id, "csv", "auto", data, timezone_name="America/Phoenix")
    assert r["stats"]["skipped"] == 0
    found = dormant_names(db, tenant)
    assert set(found) == {"Ana Old"}  # Ben came 10 days ago
    ana = found["Ana Old"]
    assert ana.email == "ana@example.com" and ana.email_opt_in is True and ana.ltv == 300


def test_a_clients_file_with_a_last_visit_column_gives_dormant_patients(db, tenant):
    data = (f"Client Id,First Name,Last Name,Email,Marketing Email,Last Visit,Total Spent\n"
            f"c1,Cleo,Gone,cleo@example.com,Oui,{day(150)},\"1,200\"\n"
            f"c2,Dan,Here,dan@example.com,Oui,{day(5)},80\n"
            f"c3,Eve,Unknown,eve@example.com,Non,,0\n").encode()
    sync.ingest_csv(db, tenant.id, "csv", "auto", data, timezone_name="America/Phoenix")
    found = dormant_names(db, tenant)
    assert set(found) == {"Cleo Gone"}  # Eve has no date, so she is not dormant, just unknown
    cleo = found["Cleo Gone"]
    assert cleo.ltv == 1200 and cleo.visit_count == 1 and cleo.email_opt_in is True
    assert patients.find_patient_by_email(db, tenant.id, "eve@example.com").last_visit_at is None


def test_french_clients_file_with_last_visit(db, tenant):
    data = ("Prénom;Nom;Courriel;Consentement email;Dernière visite\r\n"
            f"Élodie;Martin;elodie@example.com;Oui;{(datetime.now() - timedelta(days=120)).strftime('%d/%m/%Y')}\r\n").encode("utf-8")
    sync.ingest_csv(db, tenant.id, "csv", "auto", data, timezone_name="Europe/Paris")
    assert "Élodie Martin" in dormant_names(db, tenant)


@pytest.mark.parametrize("header", ["Date de dernière visite", "Date de la dernière visite", "Dernier passage",
                                    "Date du dernier rendez-vous", "Dernier RDV"])
def test_french_last_visit_headers(db, tenant, header):
    data = (f"Identifiant client;Prénom;Nom;Courriel;{header}\r\n"
            f"F1;Zoé;Durand;zoe@example.com;{(datetime.now() - timedelta(days=120)).strftime('%d/%m/%Y')}\r\n").encode("utf-8")
    sync.ingest_csv(db, tenant.id, "csv", "auto", data, timezone_name="Europe/Paris")
    assert "Zoé Durand" in dormant_names(db, tenant)


def test_a_us_client_list_in_a_french_clinic_reads_every_last_visit_month_first(db, tenant):
    """12/13/2026 proves the file is month first, so 11/03/2026 is 3 November, not 11 March."""
    tenant.timezone = "Europe/Paris"
    # a recent date that reads both ways (day 12 or less), so only the file's other row can settle it
    recent = next(d for d in (datetime.now(timezone.utc) - timedelta(days=n) for n in range(30, 60))
                  if d.day <= 12 and d.day != d.month)
    data = ("Client Id,First Name,Last Name,Email,Last Visit\n"
            "c1,Una,Early,una@example.com,12/13/2025\n"
            f"c2,Vic,Recent,vic@example.com,{recent.strftime('%m/%d/%Y')}\n").encode()
    sync.ingest_csv(db, tenant.id, "csv", "auto", data, timezone_name="Europe/Paris")
    vic = patients.find_patient_by_email(db, tenant.id, "vic@example.com")
    assert vic.last_visit_at.astimezone(ZoneInfo("Europe/Paris")).date() == recent.date()
    assert set(dormant_names(db, tenant)) == {"Una Early"}


def test_a_bad_last_visit_is_reported_and_the_client_is_still_imported(db, tenant):
    data = b"Client Id,First Name,Email,Last Visit\nc1,Zed,zed@example.com,not a date\n"
    r = sync.ingest_csv(db, tenant.id, "csv", "auto", data, timezone_name="UTC")
    assert any("last visit date not understood" in s for s in r["skipped"])
    assert patients.find_patient_by_email(db, tenant.id, "zed@example.com") is not None


def test_importing_the_same_file_twice_does_not_double_the_visit(db, tenant):
    data = f"Client Id,First Name,Email,Last Visit\nc1,Cleo,cleo@example.com,{day(100)}\n".encode()
    for _ in range(2):
        sync.ingest_csv(db, tenant.id, "csv", "auto", data, timezone_name="UTC")
    assert dormant_names(db, tenant)["Cleo"].visit_count == 1


def test_naming_the_file_type_still_works(db, tenant):
    data = f"Client Id,First Name,Email,Last Visit\nc1,Cleo,cleo@example.com,{day(100)}\n".encode()
    sync.ingest_csv(db, tenant.id, "csv", "client", data, timezone_name="UTC")
    assert "Cleo" in dormant_names(db, tenant)


def test_a_visits_file_with_consent_columns_updates_clients_that_already_exist(db, tenant):
    first = (f"Appointment Id,Guest Id,First Name,Email,Receive Marketing Email,Receive Marketing SMS,Mobile Number,Start Time,Status\n"
             f"a1,g1,Ana,ana@example.com,No,No,+33750199297,{day(200)},Closed\n").encode()
    sync.ingest_csv(db, tenant.id, "csv", "auto", first, timezone_name="UTC")
    ana = patients.find_patient_by_email(db, tenant.id, "ana@example.com")
    assert ana.sms_opt_in is False and ana.email_opt_in is False
    again = first.replace(b",No,No,", b",Yes,Yes,")
    sync.ingest_csv(db, tenant.id, "csv", "auto", again, timezone_name="UTC")
    db.refresh(ana)
    assert ana.sms_opt_in is True and ana.email_opt_in is True


def test_a_visits_file_without_consent_columns_leaves_consent_alone(db, tenant):
    with_consent = (f"Appointment Id,Guest Id,First Name,Email,Receive Marketing Email,Mobile Number,Start Time,Status\n"
                    f"a1,g1,Ana,ana@example.com,Yes,+33750199297,{day(200)},Closed\n").encode()
    sync.ingest_csv(db, tenant.id, "csv", "auto", with_consent, timezone_name="UTC")
    later = f"Appointment Id,Guest Id,Start Time,Status\na2,g1,{day(100)},Closed\n".encode()
    sync.ingest_csv(db, tenant.id, "csv", "auto", later, timezone_name="UTC")
    assert patients.find_patient_by_email(db, tenant.id, "ana@example.com").email_opt_in is True


def test_an_unsubscribed_patient_is_not_resubscribed_by_a_visits_file(db, tenant):
    data = (f"Appointment Id,Guest Id,First Name,Email,Receive Marketing Email,Start Time,Status\n"
            f"a1,g1,Ana,ana@example.com,Yes,{day(200)},Closed\n").encode()
    sync.ingest_csv(db, tenant.id, "csv", "auto", data, timezone_name="UTC")
    ana = patients.find_patient_by_email(db, tenant.id, "ana@example.com")
    patients.mark_email_opted_out(db, ana.id)
    sync.ingest_csv(db, tenant.id, "csv", "auto", data, timezone_name="UTC")
    db.refresh(ana)
    assert ana.email_opt_in is False
