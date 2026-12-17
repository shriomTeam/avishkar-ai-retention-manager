"""CSV and Excel import of French exports: headers, semicolons, accents, day-first dates, comma decimals,
separate date and time columns, Oui/Non, French phone numbers, and an .xlsx renamed to .csv."""

import io
import zipfile
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.security import Principal, current_principal, require_owner
from app.main import create_app
from app.modules import patients
from app.modules.connectors import read_csv
from app.modules.connectors.csv_ingest import GenericCsvIngestor, norm
from app.modules.patients import normalize_phone


def events(entity, data, tz="Europe/Paris"):
    return [e for e in GenericCsvIngestor(tz).parse(entity, read_csv(data))]


# ---------- small helpers ----------

def test_norm_ignores_accents_and_case():
    assert norm("Téléphone") == "telephone" and norm("Prénom") == "prenom" and norm("E-Mail") == "email"


def test_money_understands_french_and_english():
    m = GenericCsvIngestor.parse_money
    assert m("130,50") == Decimal("130.50") and m("3 250 €") == Decimal("3250")
    assert m("1.234,50") == Decimal("1234.50") and m("1,234.50") == Decimal("1234.50")
    assert m("$450.00") == Decimal("450.00") and m("(12.00)") == Decimal("-12.00") and m("abc") is None


def test_phone_numbers_from_france_are_kept():
    assert normalize_phone("+33750199297") == "+33750199297"
    assert normalize_phone("07 50 19 92 97") == "+33750199297"
    assert normalize_phone("+33 (0)7 50 19 92 97") == "+33750199297"
    assert normalize_phone("0033750199297") == "+33750199297"
    assert normalize_phone("(602) 555-1234") == "+16025551234"
    assert normalize_phone("12345") is None and normalize_phone("") is None and normalize_phone("+12") is None


# ---------- French CSV files ----------

FR_CLIENTS = ("Prénom;Nom;Courriel;Téléphone;Consentement SMS;Consentement email\r\n"
              "Élodie;Martin;elodie@example.com;07 50 19 92 97;Oui;Non\r\n"
              "Zoé;Durand;;+33 6 11 22 33 44;Non;Non\r\n").encode("cp1252")  # Windows-1252, semicolons


def test_french_client_file_with_semicolons_and_cp1252():
    a, b = events("client", FR_CLIENTS)
    assert (a.payload.first_name, a.payload.last_name, a.payload.email) == ("Élodie", "Martin", "elodie@example.com")
    assert a.payload.sms_opt_in is True and a.payload.email_opt_in is False
    assert b.payload.first_name == "Zoé" and b.payload.phone == "+33 6 11 22 33 44"


FR_APPTS = ("Date du RDV;Heure du RDV;Nom du client;E-Mail;Telephone;Nom prestation;Prix prestation;Collaborateur;Venu\r\n"
            "25/12/2025;17:00;Élodie Martin;elodie@example.com;;Soin du visage;130,50;AMINA;Oui\r\n"
            "03/04/2025;10:30;Zoé Durand;;0611223344;Massage;140;SHAUNA;Non\r\n"
            "04/04/2025;11:00;Zoé Durand;;0611223344;Massage;140;SHAUNA;\r\n").encode("utf-8")


def test_french_appointments_dates_prices_and_attendance():
    one, two, three = events("appointment", FR_APPTS)
    a, b, c = one.payload, two.payload, three.payload
    assert a.start_at == datetime(2025, 12, 25, 16, 0, tzinfo=timezone.utc)  # 17:00 in Paris (winter, UTC+1)
    assert a.price == Decimal("130.50") and a.status == "closed" and a.service_name == "Soin du visage"
    assert a.provider_name == "AMINA"
    assert b.start_at.month == 4 and b.start_at.day == 3 and b.status == "no_show"  # 03/04 is 3 April in France
    assert c.status == "other"  # Venu left blank on a past visit: not counted as a visit
    assert a.guest.first_name == "Élodie" and a.guest.email == "elodie@example.com"
    assert b.guest_external_id == c.guest_external_id  # same phone, same client


def test_day_over_twelve_settles_the_date_order_even_for_a_us_clinic():
    data = b"Start Time;Client;Email\r\n25/12/2025;A B;a@x.com\r\n03/04/2025;C D;c@x.com\r\n"
    first, second = events("appointment", data, tz="America/Phoenix")
    assert first.payload.start_at.day == 25 and second.payload.start_at.month == 4


def test_us_dates_stay_month_first_for_a_us_clinic():
    (e,) = events("appointment", b"Start Time,Email\r\n03/04/2025,a@x.com\r\n", tz="America/Phoenix")
    assert e.payload.start_at.month == 3


def test_a_future_visit_with_no_status_is_booked():
    (e,) = events("appointment", b"Date,Email\r\n2099-01-02,a@x.com\r\n")
    assert e.payload.status == "booked"


def test_french_sales_file():
    data = ("N° facture;Date de facture;Client;Courriel;Article;Quantité;Montant TTC;Statut\r\n"
            "F-1;24/12/2025;A B;a@x.com;Soin;1;130,50;Payée\r\nF-1;24/12/2025;A B;a@x.com;Crème;2;40;Payée\r\n")
    (sale,) = events("sale", data.encode("utf-8"))
    assert sale.payload.total == Decimal("170.50") and len(sale.payload.lines) == 2 and sale.payload.status == "closed"


# ---------- errors say what is wrong ----------

def test_missing_columns_are_named_instead_of_skipping_every_row():
    with pytest.raises(ValueError) as e:
        events("appointment", b"Foo,Bar\r\n1,2\r\n")
    assert str(e.value).startswith("No column found for: start date; client (id, email or phone).")
    assert "Columns in the file: Foo, Bar" in str(e.value)


def test_unreadable_date_is_reported_with_the_value():
    out = events("appointment", b"Date,Email\r\nbientot,a@x.com\r\n")
    assert out == ["row 2: date not understood (bientot)"]


def test_old_excel_files_get_a_clear_message():
    with pytest.raises(ValueError, match="old Excel"):
        read_csv(b"\xd0\xcf\x11\xe0" + b"0" * 20)


# ---------- Excel files, also when renamed to .csv ----------

def make_xlsx(sheets: dict[str, list[list]]) -> bytes:
    """A minimal workbook. A value that is a float in a column named *date* is written as an Excel date."""
    def cell(ref, v, style=0):
        if isinstance(v, (int, float)):
            return f'<c r="{ref}" s="{style}"><v>{v}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{v}</t></is></c>'

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("xl/styles.xml",
                   '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>')
        for n, rows in enumerate(sheets.values(), start=1):
            body = ""
            for r, row in enumerate(rows, start=1):
                cells = "".join(cell(f"{chr(65 + c)}{r}", v, 1 if isinstance(v, float) else 0) for c, v in enumerate(row))
                body += f'<row r="{r}">{cells}</row>'
            z.writestr(f"xl/worksheets/sheet{n}.xml",
                       '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       f"<sheetData>{body}</sheetData></worksheet>")
    return out.getvalue()


def test_xlsx_picks_the_sheet_that_looks_like_appointments():
    book = make_xlsx({
        "Statistiques": [["Total prestations", "Pris en salon"], [25, 4]],
        "Détails RDV": [["Date du RDV", "Heure du RDV", "Nom du client", "E-Mail", "Nom prestation", "Prix prestation", "Venu"],
                        ["2025-12-01", "17:00", "Tatiana N", "t@x.com", "Soin", 130, "Oui"],
                        [46000.5, "09:30", "Sofiane", "s@x.com", "Soin", 130, "Non"]],
    })
    one, two = events("appointment", book)
    assert one.payload.start_at == datetime(2025, 12, 1, 16, 0, tzinfo=timezone.utc)
    assert one.payload.price == Decimal("130") and one.payload.status == "closed"
    assert two.payload.start_at.year == 2025 and two.payload.status == "no_show"  # an Excel date number (with a time) becomes a real date


def test_xlsx_with_nothing_useful_says_which_columns_it_found():
    with pytest.raises(ValueError, match="Columns in the file: Total prestations"):
        events("appointment", make_xlsx({"Stats": [["Total prestations", "Pris en salon"], [1, 2]]}))


def test_broken_xlsx_is_rejected_cleanly():
    with pytest.raises(ValueError, match="not a valid Excel"):
        read_csv(b"PK\x03\x04 this is not a zip")


# ---------- through the upload endpoint ----------

@pytest.fixture
def client(db, tenant):
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    principal = Principal(owner.id, tenant.id, "owner", owner.email)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: principal
    app.dependency_overrides[require_owner] = lambda: principal
    return TestClient(app)


def test_upload_french_files_creates_clients_from_the_appointment_file(client, db, tenant):
    r = client.post("/api/connections/csv/csv", data={"entity": "appointment"},
                    files={"file": ("rdv.csv", FR_APPTS, "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["stats"]["appointments"] == 3 and r.json()["stats"]["skipped"] == 0
    assert r.json()["stats"].get("placeholder_clients", 0) == 0  # names came from the same file
    found = patients.find_patient_by_email(db, tenant.id, "elodie@example.com")
    assert found.first_name == "Élodie" and found.visit_count == 1 and found.ltv == Decimal("130.50")


def test_upload_xlsx_named_csv_and_a_bad_file_gives_400(client):
    book = make_xlsx({"Détails RDV": [["Date du RDV", "E-Mail", "Venu"], ["2025-12-01", "t@x.com", "Oui"]]})
    ok = client.post("/api/connections/csv/csv", data={"entity": "appointment"},
                     files={"file": ("export (1).csv", book, "text/csv")})
    assert ok.status_code == 200 and ok.json()["stats"]["appointments"] == 1
    bad = client.post("/api/connections/csv/csv", data={"entity": "appointment"},
                      files={"file": ("x.csv", b"Foo,Bar\r\n1,2\r\n", "text/csv")})
    assert bad.status_code == 400 and bad.json()["detail"].startswith("No column found for:")
