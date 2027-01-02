"""The Services page (one list of services for the whole product) and Settings > Data import (column matching,
required fields, and a log of every uploaded file)."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import get_db
from app.main import create_app
from app.modules import imports, patients, tenancy
from app.modules.clinic_services import ClinicService
from app.modules.templates import service as templates
from app.orchestration import import_mapped_file


def day(n: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%d/%m/%Y")


# A French visits export with no consent column, like Planity's "Détails RDV".
HEADERS = "Nom du client;E-Mail;Telephone;Categorie prestation;Nom prestation;Duree prestation en minutes;Prix prestation;Date du RDV;Venu"
PLANITY = (f"{HEADERS}\n"
           f"Marie DUPONT;marie@example.com;06 12 34 56 78;Visage;Soin visage hydratant;45;80 €;{day(20)};Oui\n"
           f"Paul MARTIN;paul@example.com;06 98 76 54 32;Laser;Épilation laser jambes;30;120 €;{day(400)};Oui\n").encode()
MAPPING = {"full_name": "Nom du client", "email": "E-Mail", "phone": "Telephone", "category": "Categorie prestation",
           "service": "Nom prestation", "duration": "Duree prestation en minutes", "price": "Prix prestation",
           "visit_date": "Date du RDV", "status": "Venu"}


@pytest.fixture
def owner(db, tenant, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_mode", "dev")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app)
    email = next(u.email for u in tenancy.list_users(db, tenant.id) if u.role == "owner")
    assert c.post("/api/auth/dev-login", json={"email": email}).status_code == 200
    return c


def _services(db, tenant) -> dict[str, ClinicService]:
    return {s.name: s for s in db.scalars(select(ClinicService).where(ClinicService.tenant_id == tenant.id))}


def _upload_services(owner, content: bytes, name="services.csv"):
    return owner.post("/api/services/import", files={"file": (name, content, "text/csv")})


def _import(owner, content=PLANITY, mapping=None, **form):
    data = {"mapping": json.dumps(mapping or MAPPING), **{k: str(v).lower() if isinstance(v, bool) else v for k, v in form.items()}}
    return owner.post("/api/imports", files={"file": ("export.csv", content, "text/csv")}, data=data)


# ---------- Services page ----------

def test_staff_add_change_and_remove_a_service(owner, db, tenant):
    r = owner.post("/api/services", json={"name": "Hydrafacial", "category": "Facials", "duration_minutes": 45, "price": 180})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["interval_days"] == 28 and s["source"] == "rule" and s["duration_minutes"] == 45 and s["price"] == 180
    assert owner.post("/api/services", json={"name": "hydrafacial "}).status_code == 400  # the same service
    r = owner.put(f"/api/services/{s['id']}", json={"interval_days": 35, "family": "Facials", "notes": "Book 60 min"})
    assert r.json()["interval_days"] == 35 and r.json()["family"] == "Facials" and r.json()["notes"] == "Book 60 min"
    assert owner.put(f"/api/services/{s['id']}", json={"is_addon": True}).json()["interval_days"] is None
    assert owner.put(f"/api/services/{s['id']}", json={"interval_days": 0}).status_code == 422
    assert owner.delete(f"/api/services/{s['id']}").status_code == 200
    assert "Hydrafacial" not in _services(db, tenant)


def test_a_service_the_visits_use_is_switched_off_not_deleted(owner, db, tenant):
    import_mapped_file(db, tenant, PLANITY, "export.csv", sheet=None, mapping=MAPPING)
    s = _services(db, tenant)["Soin visage hydratant"]
    assert s.visits == 1
    owner.delete(f"/api/services/{s.id}")
    import_mapped_file(db, tenant, PLANITY, "export.csv", sheet=None, mapping=MAPPING)  # the next file keeps it off
    assert _services(db, tenant)["Soin visage hydratant"].enabled is False


def test_the_template_can_be_uploaded_as_it_is(owner, db, tenant):
    template = owner.get("/api/services/template.csv")
    assert template.status_code == 200 and template.text.startswith("name,category")
    r = _upload_services(owner, template.content)
    assert r.status_code == 200, r.text
    assert r.json()["new_services"] == 3 and r.json()["kind"] == "list"
    svc = _services(db, tenant)
    assert svc["Botox - forehead"].interval_days == 90 and svc["Botox - forehead"].source == "file"
    assert svc["LED mask add-on"].is_addon and svc["LED mask add-on"].interval_days is None
    assert svc["Hydrafacial"].duration_minutes == 45 and float(svc["Hydrafacial"].price) == 180
    log = imports.list_logs(db, tenant.id, kind="services")[0]
    assert log["status"] == "done" and log["stats"]["new_services"] == 3 and log["rows_read"] == 3


def test_a_visits_export_gives_its_services_and_saves_no_client(owner, db, tenant):
    r = _upload_services(owner, PLANITY, "export.csv")
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "visits" and r.json()["new_services"] == 2
    facial = _services(db, tenant)["Soin visage hydratant"]
    assert (facial.category, facial.duration_minutes, float(facial.price)) == ("Visage", 45, 80)
    assert not db.scalar(select(func.count()).select_from(patients.Patient).where(patients.Patient.tenant_id == tenant.id))


def test_a_client_list_is_refused_and_logged(owner, db, tenant):
    r = _upload_services(owner, b"Nom;Email;Telephone\nMarie Dupont;marie@example.com;0612345678\nPaul Martin;paul@example.com;0698765432")
    assert r.status_code == 400 and "client file" in r.json()["detail"]
    log = imports.list_logs(db, tenant.id, kind="services")[0]
    assert log["status"] == "failed" and "client file" in log["error"]
    assert _services(db, tenant) == {}


def test_a_file_never_overwrites_what_staff_set(owner, db, tenant):
    owner.post("/api/services", json={"name": "Botox - forehead", "interval_days": 60})
    r = _upload_services(owner, b"Service,Rebook after (days),Price\nBotox - forehead,90,250\n")
    assert r.json()["kept_services"] == 1
    botox = _services(db, tenant)["Botox - forehead"]
    assert botox.interval_days == 60 and float(botox.price) == 250  # staff's days kept, the empty price filled


def test_a_row_with_a_bad_value_is_reported(owner, db, tenant):
    r = _upload_services(owner, b"name,rebook_after_days\nPeel,28\nLaser,9999\n")
    assert r.json()["new_services"] == 1 and r.json()["problems"] == ["row 3: Rebook after must be between 1 and 730 days"]


def test_a_service_added_by_hand_reaches_admin_criteria(owner, db, tenant):
    owner.post("/api/services", json={"name": "Hydrafacial glow", "category": "Facials"})
    assert "Hydrafacial glow" in {v["name"] for v in templates.own_names(db, tenant.id).services.values()}


# ---------- Data import ----------

def test_the_preview_proposes_columns_and_asks_for_consent(owner):
    r = owner.post("/api/imports/preview", files={"file": ("export.csv", PLANITY, "text/csv")})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["mapping"]["service"] == "Nom prestation" and p["mapping"]["duration"] == "Duree prestation en minutes"
    assert p["missing"] == [] and p["missing_for_import"] == ["Consent (SMS, email or WhatsApp)"]
    assert p["consent_keys"] == ["sms_opt_in", "email_opt_in", "whatsapp_opt_in"] and p["ai_asked"] is False


def test_an_import_needs_a_consent_column_or_staff_saying_there_is_none(owner, db, tenant):
    r = _import(owner)
    assert r.status_code == 400 and "Consent" in r.json()["detail"]
    failed = imports.list_logs(db, tenant.id)[0]
    assert failed["status"] == "failed" and failed["page"] == "data_import"
    assert not db.scalar(select(func.count()).select_from(patients.Patient).where(patients.Patient.tenant_id == tenant.id))
    r = _import(owner, no_consent_column=True)
    assert r.status_code == 200, r.text
    assert r.json()["details"]["clients"] == 2


@pytest.mark.parametrize("missing", ["service", "visit_date"])
def test_service_and_visit_date_are_required(owner, missing):
    r = _import(owner, mapping={k: v for k, v in MAPPING.items() if k != missing}, no_consent_column=True)
    assert r.status_code == 400 and "Choose a column for" in r.json()["detail"]


def test_a_client_needs_a_name_email_or_phone(owner):
    mapping = {k: v for k, v in MAPPING.items() if k not in ("full_name", "email", "phone")}
    r = _import(owner, mapping=mapping, no_consent_column=True)
    assert r.status_code == 400 and "Client name, email or phone" in r.json()["detail"]


def test_the_log_says_what_was_read_and_saved(owner, db, tenant):
    r = _import(owner, no_consent_column=True, mapping_source="rules")
    log = imports.get_log(db, tenant.id, uuid.UUID(r.json()["log_id"]))
    s = log["stats"]
    assert log["status"] == "done" and log["rows_read"] == 2 and log["no_consent_column"] is True
    assert (s["clients"], s["new_clients"], s["updated_clients"], s["visits"], s["services"], s["new_services"]) == (2, 2, 0, 2, 2, 2)
    assert s["with_email"] == 2 and s["consent"]["whatsapp"] == {"yes": 0, "no": 0}
    assert s["ai_intervals"] == 0  # the AI is off in tests: the log must not claim it set any interval
    assert log["headers"][0] == "Nom du client" and log["mapping"]["service"] == "Nom prestation"
    assert log["mapping_source"] == "rules" and log["ai_columns"] == []
    again = imports.get_log(db, tenant.id, uuid.UUID(_import(owner, no_consent_column=True).json()["log_id"]))
    assert (again["stats"]["new_clients"], again["stats"]["updated_clients"]) == (0, 2)
    assert [x["id"] for x in owner.get("/api/imports").json()["imports"]][:2] == [again["id"], log["id"]]


def test_a_changed_mapping_is_logged_as_chosen_by_staff(owner, db, tenant):
    r = _import(owner, no_consent_column=True, mapping_source="ai", edited=True)
    assert imports.get_log(db, tenant.id, uuid.UUID(r.json()["log_id"]))["mapping_source"] == "staff"


def test_the_log_keeps_only_column_names_of_what_the_ai_got(owner, db, tenant):
    sent = [{"header": "Nom du client", "looks_like": "text", "sample": "Marie DUPONT"}]
    r = _import(owner, no_consent_column=True, ai_asked=True, ai_columns=json.dumps(sent))
    assert imports.get_log(db, tenant.id, uuid.UUID(r.json()["log_id"]))["ai_columns"] == [{"header": "Nom du client", "looks_like": "text"}]


def test_consent_columns_are_read_and_counted(owner, db, tenant):
    content = PLANITY.replace(b"Venu\n", b"Venu;WhatsApp consent\n", 1).replace(b";Oui\n", b";Oui;oui\n")
    r = _import(owner, content, mapping={**MAPPING, "whatsapp_opt_in": "WhatsApp consent"})
    assert r.status_code == 200, r.text
    assert r.json()["details"]["consent"]["whatsapp"] == {"yes": 2, "no": 0}
    assert patients.find_patient_by_email(db, tenant.id, "marie@example.com").whatsapp_opt_in is True


def test_the_visits_file_fills_each_services_duration_and_price(owner, db, tenant):
    _import(owner, no_consent_column=True)
    laser = _services(db, tenant)["Épilation laser jambes"]
    assert (laser.category, laser.duration_minutes, float(laser.price)) == ("Laser", 30, 120)


def test_a_service_added_without_days_is_a_suggestion_to_check(owner):
    made = owner.post("/api/services", json={"name": "Peeling doux", "category": "Soins visage"}).json()
    assert made["interval_days"] and made["source"] == "rule"
    set_by_staff = owner.post("/api/services", json={"name": "Microneedling", "interval_days": 42}).json()
    assert set_by_staff["source"] == "staff" and set_by_staff["interval_days"] == 42


# ---------- Review fixes ----------

def test_a_file_never_brings_back_a_reminder_staff_turned_off(owner, db, tenant):
    """"No reminder" is a choice, not an empty field: a price list with days must not switch it back on."""
    made = owner.post("/api/services", json={"name": "Botox - forehead", "interval_days": 90}).json()
    owner.put(f"/api/services/{made['id']}", json={"interval_days": None})
    _upload_services(owner, b"Service,Rebook after (days),Price,Add-on,Active\nBotox - forehead,90,250,yes,no\n")
    botox = _services(db, tenant)["Botox - forehead"]
    assert botox.interval_days is None and botox.is_addon is False and botox.enabled is True
    assert float(botox.price) == 250  # an empty price is still filled


def test_importing_the_same_file_again_does_not_add_up_visits(owner, db, tenant):
    for _ in range(3):
        assert _import(owner, no_consent_column=True).status_code == 200
    assert {s.name: s.visits for s in _services(db, tenant).values()} == {
        "Soin visage hydratant": 1, "Épilation laser jambes": 1}


def test_a_refund_or_a_huge_number_is_not_a_service_price(owner, db, tenant):
    rows = (f"{HEADERS}\n"
            f"Marie DUPONT;marie@example.com;0612345678;Visage;Peeling;30;-80 €;{day(30)};Oui\n"
            f"Paul MARTIN;paul@example.com;0698765432;Visage;Peeling;30;90 €;{day(20)};Oui\n"
            f"Léa PETIT;lea@example.com;0611111111;Laser;Laser aisselles;20;99999999999999999999;{day(10)};Oui\n")
    r = _import(owner, rows.encode(), no_consent_column=True)
    assert r.status_code == 200, r.text
    services = _services(db, tenant)
    assert float(services["Peeling"].price) == 90 and services["Laser aisselles"].price is None
    too_big = _upload_services(owner, b"name,price\nMassage,5000000\n").json()
    assert too_big["problems"] == ["row 2: The price must be less than 1,000,000"]


def test_a_switched_off_service_is_not_offered_in_templates_even_with_past_visits(owner, db, tenant):
    _import(owner, no_consent_column=True)
    names = lambda: {v["name"] for v in templates.own_names(db, tenant.id).services.values()}  # noqa: E731
    assert "Soin visage hydratant" in names()
    soin = _services(db, tenant)["Soin visage hydratant"]
    owner.put(f"/api/services/{soin.id}", json={"enabled": False})
    assert "Soin visage hydratant" not in names()


def test_a_client_list_can_still_be_imported_from_data_import(owner, db, tenant):
    """One row per client with a last visit date: read by its column names, as before. It marks dormant patients."""
    data = (f"Nom;Email;Telephone;Derniere visite\n"
            f"Marie DUPONT;marie@example.com;0612345678;{day(400)}\n"
            f"Paul MARTIN;paul@example.com;0698765432;{day(10)}\n").encode()
    r = owner.post("/api/connections/csv/csv", files={"file": ("clients.csv", data, "text/csv")},
                   data={"entity": "client", "page": "data_import"})
    assert r.status_code == 200, r.text
    assert r.json()["stats"]["clients"] == 2
    log = owner.get("/api/imports").json()["imports"][0]
    assert (log["kind"], log["page"], log["filename"]) == ("clients", "data_import", "clients.csv")
    assert log["stats"]["dormant"] >= 1
