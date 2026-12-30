"""A yes to WhatsApp of its own: from a file, from staff, and what consent to texts does and does not cover."""

import pytest
from sqlalchemy import select

from app.modules import actions, audit, nurture, outreach, patients
from app.modules.connectors import read_csv
from app.modules.connectors.csv_ingest import GenericCsvIngestor
from app.modules.sync import ingest_csv
from tests.test_consent import signed_in  # noqa: F401
from tests.test_whatsapp import NOON, PHONE, SENDER, client  # noqa: F401

FR = "+33612345678"
FILE = "Client ID,First Name,Last Name,Phone,SMS consent,{col}\n1,Test,Person,{phone},yes,{value}\n"


@pytest.fixture
def covered(db, tenant):
    tenant.whatsapp_from_number = SENDER
    tenant.settings = {**(tenant.settings or {}), "whatsapp_covered_by_sms": True}
    db.flush()
    return tenant


def _up(db, tenant, value, phone=PHONE, col="WhatsApp consent"):
    ingest_csv(db, tenant.id, "csv", "client", FILE.format(col=col, phone=phone, value=value).encode())
    p = db.scalar(select(patients.Patient).where(patients.Patient.tenant_id == tenant.id, patients.Patient.external_id == "1"))
    db.refresh(p)
    return p


def _history(db, tenant, p):
    return [(h.channel, h.granted, h.source) for h in patients.consent_history(db, tenant.id, p.id) if h.channel == "whatsapp"]


# ---------- files ----------

@pytest.mark.parametrize("header", ["Consentement WhatsApp", "Opt-in WhatsApp", "Accepte les messages WhatsApp", "WhatsApp marketing",
                                    "Receive Marketing WhatsApp", "Autorise WhatsApp"])
@pytest.mark.parametrize("answer,expected", [("Oui", True), ("yes", True), ("Non", False), ("", None)])
def test_a_whatsapp_consent_column_in_french_and_english(header, answer, expected):
    data = f"Id client,Prénom,Nom,Téléphone,{header}\nC1,Ana,Test,{FR},{answer}\n".encode()
    guest = list(GenericCsvIngestor("Europe/Paris").parse("client", read_csv(data)))[0].payload
    assert guest.whatsapp_opt_in is expected and guest.sms_opt_in is False and guest.email_opt_in is False


def test_a_column_for_texts_and_whatsapp_counts_for_both():
    guest = list(GenericCsvIngestor("Europe/Paris").parse("client", read_csv(
        f"Id client,Nom,Téléphone,Consentement SMS et WhatsApp\nC1,Test,{FR},Oui\n".encode())))[0].payload
    assert guest.sms_opt_in and guest.whatsapp_opt_in


def test_a_number_column_named_whatsapp_is_not_consent():
    guest = list(GenericCsvIngestor("Europe/Paris").parse("client", read_csv(
        f"Id client,Nom,Téléphone,WhatsApp\nC1,Test,{FR},Oui\n".encode())))[0].payload
    assert guest.whatsapp_opt_in is None


def test_import_saves_the_answer_and_a_blank_or_missing_column_keeps_it(db, tenant):
    p = _up(db, tenant, "yes")
    assert p.whatsapp_opt_in is True and _history(db, tenant, p) == [("whatsapp", True, "csv")]
    assert _up(db, tenant, "").whatsapp_opt_in is True
    assert _up(db, tenant, "yes", col="Notes").whatsapp_opt_in is True
    p = _up(db, tenant, "no")
    assert p.whatsapp_opt_in is False and _history(db, tenant, p)[0] == ("whatsapp", False, "csv")


def test_a_no_in_the_file_beats_consent_to_texts(db, covered):
    p = _up(db, covered, "")
    assert p.whatsapp_opt_in is None and actions.whatsapp_block(p, covered) is None  # nobody asked: texts cover it
    p = _up(db, covered, "no")
    assert p.sms_opt_in and actions.whatsapp_block(p, covered) == "no_whatsapp_consent"
    assert _history(db, covered, p) == [("whatsapp", False, "csv")]


def test_no_file_undoes_a_stop(db, covered):
    p = _up(db, covered, "yes")
    outreach.record_inbound_whatsapp(db, SENDER, PHONE, "STOP", "WA-1")
    p = _up(db, covered, "yes")
    assert p.whatsapp_opt_in is False and p.whatsapp_opted_out_at
    # also when the number comes back under another client
    ingest_csv(db, covered.id, "csv", "client", FILE.format(col="WhatsApp consent", phone=PHONE, value="yes").replace("\n1,", "\n2,").encode())
    other = db.scalar(select(patients.Patient).where(patients.Patient.tenant_id == covered.id, patients.Patient.external_id == "2"))
    assert other.whatsapp_opt_in is False and actions.whatsapp_block(other, covered) == "no_whatsapp_consent"


def test_the_tick_box_at_import_never_gives_whatsapp_consent(db, tenant):
    data = f"Client ID,First Name,Last Name,Phone\n1,Test,Person,{FR}\n".encode()
    ingest_csv(db, tenant.id, "csv", "client", data, assume_consent=True)
    p = db.scalar(select(patients.Patient).where(patients.Patient.external_id == "1", patients.Patient.tenant_id == tenant.id))
    assert p.sms_opt_in and p.whatsapp_opt_in is None


def test_the_nurture_file_reads_the_column_too(db, tenant):
    data = f"Client,Téléphone,Date du RDV,Prestation,Accord WhatsApp\nAna Test,{FR},03/11/2026,Soin,Oui\nZoé Test,+33612345679,03/11/2026,Soin,\n".encode()
    header = ["Client", "Téléphone", "Date du RDV", "Prestation", "Accord WhatsApp"]
    mapping = nurture.importer.guess_mapping(header, [["Ana Test", FR, "03/11/2026", "Soin", "Oui"]])
    assert mapping["whatsapp_opt_in"] == "Accord WhatsApp"
    nurture.service.import_file(db, tenant, data, "f.csv", sheet=None, mapping=mapping, consent=True, user_email="o@example.com")
    people = {p.first_name: p for p in db.scalars(select(patients.Patient).where(patients.Patient.tenant_id == tenant.id))}
    assert people["Ana"].whatsapp_opt_in is True and people["Zoé"].whatsapp_opt_in is None and people["Zoé"].sms_opt_in


# ---------- France ----------

def test_in_france_texts_never_cover_whatsapp(client, db, covered, make_patient):  # noqa: F811
    p, abroad = make_patient(phone=FR), make_patient(phone=PHONE)
    assert actions.whatsapp_block(p, covered) == "no_whatsapp_consent"  # a French number
    assert actions.whatsapp_block(abroad, covered) is None
    assert client.get("/api/whatsapp").json()["own_consent_only"] is False
    covered.timezone = "Europe/Paris"
    assert actions.whatsapp_block(abroad, covered) == "no_whatsapp_consent"  # a clinic in France
    assert client.get("/api/whatsapp").json()["own_consent_only"] is True
    assert outreach.check_eligibility(db, covered, p, "whatsapp", NOON) == "no_whatsapp_consent"
    p.whatsapp_opt_in = True
    assert outreach.check_eligibility(db, covered, p, "whatsapp", NOON) is None


# ---------- staff ----------

def test_front_desk_records_a_yes_with_who_and_how(db, covered, signed_in, make_patient):  # noqa: F811
    desk, email = signed_in("desk")
    p = make_patient(phone=FR)
    before = desk.get(f"/api/patients/{p.id}/consent").json()["whatsapp"]
    assert before["allowed"] is False and before["basis"] is None and before["refused"] is False
    for _ in range(2):  # a double click is one entry
        assert desk.post(f"/api/patients/{p.id}/whatsapp-opt-in", json={"how": "in_person"}).status_code == 200
    view = desk.get(f"/api/patients/{p.id}/consent").json()
    assert view["whatsapp"]["allowed"] is True and view["whatsapp"]["basis"] == "own"
    assert [h | {"at": None} for h in view["history"] if h["channel"] == "whatsapp"] == [
        {"at": None, "channel": "whatsapp", "granted": True, "source": "staff_in_person", "by": email}]
    assert [e.meta["consent_on"] for e in audit.for_patient(db, covered.id, p.id, ["record_changed"])] == [["whatsapp"]]
    entry = db.scalar(select(audit.AuditEvent).where(audit.AuditEvent.event_type == "whatsapp_opt_in"))
    assert p.first_name not in entry.summary and entry.actor_type == "user"
    assert desk.post(f"/api/patients/{p.id}/whatsapp-opt-in", json={}).status_code == 422  # how is part of the proof


def test_staff_cannot_undo_a_stop(db, covered, signed_in, make_patient):  # noqa: F811
    desk, _ = signed_in("desk")
    p, url = make_patient(phone=PHONE), "/api/patients/{}/whatsapp-opt-in"
    outreach.record_inbound_whatsapp(db, SENDER, PHONE, "STOP", "WA-1")
    r = desk.post(url.format(p.id), json={"how": "phone"})
    assert r.status_code == 409 and "START" in r.json()["detail"]
    assert desk.post(url.format(make_patient(phone=None).id), json={"how": "phone"}).status_code == 409
    outreach.record_inbound_whatsapp(db, SENDER, PHONE, "START", "WA-2")
    assert desk.post(url.format(p.id), json={"how": "phone"}).status_code == 200


def test_one_persons_start_is_not_a_no_of_the_others(db, covered, make_patient):
    mother, daughter = make_patient(phone=PHONE), make_patient(phone=PHONE)
    patients.mark_whatsapp(db, mother.id, opted_in=False)
    assert actions.whatsapp_block(daughter, covered) == "no_whatsapp_consent"
    patients.mark_whatsapp(db, mother.id, opted_in=True)
    assert mother.whatsapp_opt_in is True and daughter.whatsapp_opt_in is None


# ---------- +1 ----------

@pytest.mark.parametrize("phone,us", [
    ("+16025551234", True), ("+12125551234", True), ("+17875551234", True),  # Phoenix, New York, Puerto Rico
    ("+15145551234", False), ("+14165551234", False), ("+18765551234", False), ("+33612345678", False), (None, False)])
def test_only_us_numbers_are_left_out(covered, make_patient, phone, us):
    assert patients.is_us_number(phone) is us
    if phone:
        block = actions.whatsapp_block(make_patient(phone=phone, whatsapp_opt_in=True), covered)
        assert block == ("whatsapp_us_number" if us else None)
