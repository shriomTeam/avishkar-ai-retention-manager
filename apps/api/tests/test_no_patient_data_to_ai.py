"""The rule behind the outreach program: the AI never sees a patient, and no message is written by it for one.

The AI is switched ON in these tests, with a spy in the place of the Google client. Whatever would have left our system
is recorded, and then searched for everything we know about the patients.
"""

import ast
import inspect
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Literal, get_args, get_origin

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.config import Settings, get_settings
from app.modules import (
    actions,
    ai_agent,
    brand,
    clinic_services,
    nurture,
    outreach,
    patients,
    templates,
    whatsapp_send,
)
from app.modules.actions.service import KIND_LABELS
from app.modules.ai_agent import TemplateSpec
from app.modules.ai_agent import service as ai_service
from app.modules.templates import segments
from app.modules.templates import service as pool
from app.modules.tenancy import merge_settings
from app.modules.translation import translate_for_display
from app.modules.whatsapp_connect import coexistence
from app.orchestration import import_client_file, import_mapped_file, import_services_file

APP = Path(__file__).resolve().parents[1] / "app"
NOW = datetime.now(timezone.utc)
SECRET = {"first_name": "Zephyrine", "last_name": "Quillfeather", "email": "zq.private@example.org", "phone": "+33698765432"}


def ask_ai(db, tenant, **kw):
    """Prepare a request and send it, as the page does in two steps."""
    return pool.run_job(db, tenant.id, pool.prepare_job(db, tenant.id, **kw).id)


@pytest.fixture
def ai_spy(monkeypatch):
    """The AI is on. Every call is recorded; the answer is an error, as when the provider is down."""
    sent = []

    def generate_content(*, model, contents, config):
        sent.append(f"{config.system_instruction}\n{contents}")
        raise RuntimeError("provider down")

    s = get_settings()
    monkeypatch.setattr(s, "ai_enabled", True)
    monkeypatch.setattr(s, "gcp_project", "p")
    monkeypatch.setattr(ai_service, "_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    return sent


@pytest.fixture
def someone(db, tenant, make_patient):
    p = make_patient(**SECRET)
    patients.upsert_appointment(db, tenant.id, "test", "v1", patient_id=p.id, service_name="Botox for Zephyrine (allergic to lidocaine)",
                                provider_name="Dr Ravenscroft", start_at=NOW - timedelta(days=200), status="closed")
    patients.recompute_stats(db, tenant.id, NOW)
    db.refresh(p)
    return p


# ---------- what the code can do ----------

def test_the_ai_module_cannot_read_a_patient():
    """It imports no other module, so no query and no patient object can end up in it."""
    for f in (APP / "modules" / "ai_agent").glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text())):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names] if isinstance(node, ast.Import) else []
            for n in names:
                assert not (n.startswith("app.modules") and not n.startswith("app.modules.ai_agent")), f"{f.name} imports {n}"
                assert not n.startswith(("sqlalchemy", "app.core.db")), f"{f.name} imports {n}"


def test_only_the_ai_module_talks_to_the_provider():
    for f in APP.rglob("*.py"):
        if "ai_agent" not in f.parts:
            assert not re.search(r"\bgenai\b|generate_content|aiplatform", f.read_text()), f"{f.name} calls the AI by itself"


def test_every_ai_call_says_whether_it_can_hold_patient_data():
    assert inspect.signature(ai_service._generate).parameters["patient_data"].default is inspect.Parameter.empty
    assert Settings.model_fields["ai_patient_data_allowed"].default is False


def test_a_call_with_patient_data_is_stopped_before_the_client(ai_spy):
    with pytest.raises(ai_service.PatientDataBlocked):
        ai_service._generate(ai_service.ReplyAnalysis, "s", {"reply": "x"}, patient_data=True)
    assert ai_spy == []


# ---------- the prompt of a template ----------

SPEC = dict(purpose="reactivation", channel="sms", language="fr", slots=("first_name", "clinic_name"), max_characters=220, count=2)


def test_nothing_from_a_whatsapp_sync_reaches_the_ai(db, tenant, someone, ai_spy):
    """Coexistence: old chats and the phone's contacts are dropped before anything could read them."""
    chat = {"metadata": {"phone_number_id": "1"}, "history": [{"threads": [{"id": SECRET["phone"][1:], "messages": [
        {"from": SECRET["phone"][1:], "id": "wamid.old", "type": "text", "text": {"body": SECRET["first_name"]}}]}]}]}
    contacts = {"metadata": {"phone_number_id": "1"}, "state_sync": [{"contact": {"full_name": SECRET["last_name"]}}]}
    payload = {"entry": [{"id": "1", "changes": [{"field": "history", "value": chat},
                                                 {"field": "smb_app_state_sync", "value": contacts}]}]}
    assert whatsapp_send.events(payload) == []
    assert coexistence.history_declined(db, payload) == 0
    assert ai_spy == []


def test_a_template_prompt_has_no_field_that_takes_free_text():
    def fixed(t) -> bool:
        if get_origin(t) is Literal or t in (bool, int, type(None), Ellipsis):
            return True
        return bool(get_args(t)) and all(fixed(a) for a in get_args(t))

    for name, field in TemplateSpec.model_fields.items():
        assert fixed(field.annotation), f"{name} could carry any text"


@pytest.mark.parametrize("extra", [
    {"first_name": "Ana"}, {"phone": "+331"}, {"clinic_name": "Radiance"}, {"notes": "x"}, {"patient_id": "1"},
    {"last_visit": "2026-01-01"}, {"injector_name": "Dr X"}, {"language": "Ana"}, {"slots": ("first_name", "Ana")},
    {"treatment": "Botox for Ana"}, {"sensitive": True, "treatment": "antiwrinkle"}])
def test_an_unknown_field_or_value_is_an_error(extra):
    with pytest.raises(ValidationError):
        TemplateSpec(**{**SPEC, **extra})


def test_only_a_spec_can_be_sent(ai_spy):
    for wrong in (SPEC, SimpleNamespace(**SPEC), None):
        with pytest.raises(TypeError):
            ai_agent.draft_templates(wrong)
    assert ai_spy == []


def test_asking_for_templates_sends_the_category_and_nothing_else(db, tenant, someone, ai_spy):
    job = ask_ai(db, tenant, purpose="reactivation", channel="sms", language="en", level=1, key="antiwrinkle|6-9m|t1|injector", by="a@x.com")
    assert job.status == "failed" and len(ai_spy) == 1  # the provider is down in this test: no draft, no crash
    sent = json.loads(ai_spy[0].split("\n")[-1])
    assert sent == job.prompt  # what we keep is exactly what was sent
    assert sent["category"] == "injectables" and sent["treatment"] is None and sent["sensitive"] is True
    _nothing_private(ai_spy, tenant)
    assert "antiwrinkle" not in ai_spy[0] and "otox" not in json.dumps(sent)


def test_the_clinics_own_names_and_patient_groups_stay_with_us(db, tenant, someone, ai_spy):
    """Criteria may name a service or a practitioner. The AI gets our fixed kind of treatment and nothing about the rest."""
    someone.gender = "f"
    patients.upsert_appointment(db, tenant.id, "test", "v2", patient_id=someone.id, service_name="Soin Zephyrine Glow", service_category="Visage Deluxe",
                                provider_name="Dr Ravenscroft", start_at=NOW - timedelta(days=100), status="closed", price=777)
    level, key = segments.segment(service=segments.own_id("Soin Zephyrine Glow"), staff=segments.own_id("Dr Ravenscroft"), gender="f", spend=777, missed=True, when="weekend")
    ask_ai(db, tenant, purpose="reactivation", channel="sms", language="en", level=level, key=key, by="a@x.com")
    sent = json.loads(ai_spy[0].split("\n")[-1])
    assert (sent["treatment"], sent["category"], sent["missed_last_visit"]) == ("facial", "skin", True) and "injector_name" in sent["slots"]
    _nothing_private(ai_spy, tenant, "Glow", "Deluxe", segments.own_id("Dr Ravenscroft"), segments.own_id("Soin Zephyrine Glow"))
    assert "777" not in ai_spy[0] and "gender" not in ai_spy[0] and "weekend" not in ai_spy[0] and "service_name" not in ai_spy[0]
    # A sensitive service: not even our own word for it.
    level, key = segments.segment(service=segments.own_id("Botox for Zephyrine (allergic to lidocaine)"))
    ask_ai(db, tenant, purpose="reactivation", channel="sms", language="en", level=level, key=key, by="a@x.com")
    sent = json.loads(ai_spy[1].split("\n")[-1])
    assert sent["treatment"] is None and sent["sensitive"] is True and "treatment_name" not in sent["slots"]


def test_asking_for_a_whole_group_sends_fixed_choices_and_nothing_else(db, tenant, someone, ai_spy):
    """"Messages by treatment": several requests in one call."""
    patients.upsert_appointment(db, tenant.id, "test", "v2", patient_id=someone.id, service_name="Soin visage Zephyrine Glow",
                                provider_name="Dr Ravenscroft", start_at=NOW - timedelta(days=100), status="closed")
    plan = pool.treatment_plan(db, tenant.id, "a@x.com")
    assert [g["key"] for g in plan["groups"]] == ["injectables", "facial|any|any"]
    for group in plan["groups"]:
        jobs = pool.run_set(db, tenant.id, pool.prepare_set(db, tenant.id, group["key"], "a@x.com"))
        assert {j.status for j in jobs} == {"failed"}  # the provider is down in this test
        sent = json.loads(ai_spy[-1].split("\n")[-1])["requests"]
        assert [{k: v for k, v in r.items() if k != "item"} for r in sent] == [j.prompt for j in jobs]  # what we keep is what was sent
    assert len(ai_spy) == 2
    _nothing_private(ai_spy, tenant, "Glow")
    assert "antiwrinkle" not in ai_spy[0] and "otox" not in ai_spy[0].split("\n")[-1]


def test_only_specs_can_be_sent_as_a_set(ai_spy):
    for wrong in ([], [SPEC], [SimpleNamespace(**SPEC)], [TemplateSpec(**SPEC)] * 13):
        with pytest.raises(TypeError):
            ai_agent.draft_template_set(wrong)
    assert ai_spy == []


# ---------- whole flows, with the AI on ----------

def _nothing_private(sent: list[str], tenant, *more: str) -> None:
    for text in sent:
        for value in (*SECRET.values(), "98765432", "Botox for", "lidocaine", "Ravenscroft", tenant.name, str(tenant.id), *more):
            assert value.lower() not in text.lower(), f"{value!r} was sent to the AI"


@pytest.mark.parametrize("kind", [k for k in KIND_LABELS if k not in ("bulk_email", "reply", "reply_followup")])
def test_preparing_a_message_never_calls_the_ai(db, tenant, someone, ai_spy, kind):
    a = actions.create_action(db, someone, kind, source="manual", context="Botox for Zephyrine · 200 days",
                              meta={"service": "Botox", "treatment": "Botox", "instructions": "mention her allergy"} if kind.startswith("nurture") else None)
    templates.write_action(db, a.id)
    if kind == "outreach":
        assert "Zephyrine" in a.draft_body  # our own code put the name in
    templates.another_version(db, a)
    templates.fill_missing(db, a)
    assert ai_spy == []


def test_sending_never_calls_the_ai(db, tenant, someone, ai_spy):
    a = actions.create_action(db, someone, "outreach", source="manual", channel="sms")
    templates.write_action(db, a.id)
    actions.approve(db, tenant.id, a.id, "staff@example.com")
    noon = datetime(2026, 11, 28, 19, 0, tzinfo=timezone.utc)
    assert outreach.send_action(db, a.id, noon) == "sent"
    assert ai_spy == []


@pytest.mark.parametrize("text, result", [
    ("Hi, can I come on Friday? Zephyrine Quillfeather", "escalated"), ("I am very disappointed", "escalated"),
    ("Je suis déçue du résultat", "escalated"), ("ok", "escalated"), ("Thank you!", "recorded"), ("Merci beaucoup", "recorded")])
def test_a_reply_goes_to_a_person_and_not_to_the_ai(db, tenant, someone, ai_spy, monkeypatch, text, result):
    monkeypatch.setattr(outreach.service, "enqueue", lambda *a, **k: None)
    tenant.settings = {"sms_auto_reply": True}  # even with the old switch still on
    outreach.record_inbound_sms(db, tenant.sms_from_number, someone.phone, text, "SM-x")
    msg = db.query(outreach.Message).filter_by(provider_message_id="SM-x").one()
    assert outreach.process_inbound(db, msg.id) == result
    assert ai_spy == []


def test_messages_on_screen_are_not_sent_for_translation(db, tenant, ai_spy):
    assert translate_for_display(db, tenant.id, ["Bonjour Zephyrine, à bientôt"], "en") == {}
    assert ai_spy == []


def test_the_voice_preview_does_not_call_the_ai(tenant, ai_spy):
    for scenario in ("reactivation", "review_request", "reply"):
        assert templates.preview_voice(brand.BrandVoice(), tenant.name, None, None, scenario)["ai"] is False
    assert ai_spy == []


def test_an_import_sends_column_names_but_no_cell(db, tenant, ai_spy):
    """An export from unknown software: the matching asks the AI, with headers and the kind of each column only."""
    tenant.timezone = "Europe/Paris"
    rows = ["Qui;Joindre;Mobile;Quand;Quoi;Remarque interne",
            "Zephyrine Quillfeather;zq.private@example.org;+33698765432;12/03/2026;Botox for lips;lidocaine allergy",
            "Zephyrine Quillfeather;zq.private@example.org;+33698765432;14/05/2026;Soin visage;lidocaine allergy"]
    data = "\n".join(rows).encode()
    try:
        nurture.preview_file(db, tenant, data, "clients.csv")
    except nurture.NurtureError:
        pass
    try:
        import_client_file(db, tenant, "csv", "auto", data, filename="clients.csv")
    except (ValueError, nurture.NurtureError):
        pass
    _nothing_private(ai_spy, tenant, "Soin visage", "12/03/2026", "Quillfeather")
    assert ai_spy and all('"looks_like"' in t and "Remarque interne" in t for t in ai_spy)  # it was asked, and got the headers


def test_a_mapped_import_sends_nothing_about_the_clients(db, tenant, ai_spy):
    """The Data import page: staff confirmed the columns, so the import itself asks the AI nothing about a client.
    New services may be sent for their rebooking interval: their names only."""
    tenant.timezone = "Europe/Paris"
    rows = ["Nom du client;E-Mail;Telephone;Nom prestation;Date du RDV;Venu;Remarque interne",
            "Zephyrine Quillfeather;zq.private@example.org;+33698765432;Soin visage;12/03/2026;Oui;lidocaine allergy"]
    mapping = {"full_name": "Nom du client", "email": "E-Mail", "phone": "Telephone", "service": "Nom prestation",
               "visit_date": "Date du RDV", "status": "Venu"}
    import_mapped_file(db, tenant, "\n".join(rows).encode(), "clients.csv", sheet=None, mapping=mapping)
    _nothing_private(ai_spy, tenant, "12/03/2026", "Quillfeather", "Remarque interne")
    assert ai_spy and all("Soin visage" in t for t in ai_spy)  # the new service, for its interval, and nothing else


def test_a_services_upload_reads_services_and_never_a_client(db, tenant, ai_spy):
    """A visits export uploaded on the Services page: only its service columns are read, and the AI gets the names."""
    tenant.timezone = "Europe/Paris"
    rows = ["Nom du client;E-Mail;Telephone;Nom prestation;Categorie prestation;Date du RDV;Duree prestation en minutes",
            "Zephyrine Quillfeather;zq.private@example.org;+33698765432;Soin visage;Visage;12/03/2026;45"]
    out = import_services_file(db, tenant, "\n".join(rows).encode(), "export.csv")
    assert out["new_services"] == 1
    assert not db.scalar(select(func.count()).select_from(patients.Patient).where(patients.Patient.tenant_id == tenant.id))
    _nothing_private(ai_spy, tenant, "12/03/2026", "Quillfeather")
    assert ai_spy and all("Soin visage" in t for t in ai_spy)


def test_a_client_list_is_refused_as_a_services_file(db, tenant, ai_spy):
    """Its "Nom" column holds people. It must never become a list of services, which the AI would then see."""
    data = b"Nom;Email;Telephone\nZephyrine Quillfeather;zq.private@example.org;+33698765432\nBo Li;bo@example.org;+33611111111"
    with pytest.raises(ValueError, match="client file"):
        import_services_file(db, tenant, data, "clients.csv")
    assert ai_spy == []


@pytest.mark.parametrize("data", [
    b"Nom;Ville;Solde\nZephyrine Quillfeather;Lyon;120\nBo Li;Paris;0",
    b"Nom;Date de naissance;Ville\nZephyrine Quillfeather;01/02/1990;Lyon\nBo Li;03/04/1985;Paris",
    b"Name;Last visit;Balance\nZephyrine Quillfeather;12/03/2026;120\nBo Li;13/03/2026;0",
    b"Nom;Adresse\nZephyrine Quillfeather;1 rue de la Paix\nBo Li;2 rue du Bac",
    b"Nom\nZephyrine Quillfeather\nBo Li",
])
def test_a_list_of_people_without_contact_columns_is_refused_as_a_services_file(db, tenant, ai_spy, data):
    """A bare "Nom" or "Name" column may hold people. Without a column only a service has, it is not read as services,
    so no patient is saved as a service and no name reaches the AI."""
    with pytest.raises(ValueError, match="client file"):
        import_services_file(db, tenant, data, "clients.csv")
    assert ai_spy == []
    assert not db.scalar(select(func.count()).select_from(clinic_services.ClinicService)
                         .where(clinic_services.ClinicService.tenant_id == tenant.id))


def test_the_services_template_is_still_read(db, tenant, ai_spy):
    out = import_services_file(db, tenant, nurture.SERVICES_TEMPLATE.encode(), "template.csv")
    assert out["new_services"] == 3
    _nothing_private(ai_spy, tenant)


def test_a_file_without_a_header_row_sends_nothing(db, tenant, ai_spy):
    data = b"Zephyrine Quillfeather;zq.private@example.org;+33698765432;12/03/2026;Botox\nBo Li;bo@example.org;+33611111111;13/03/2026;Peel"
    try:
        nurture.preview_file(db, tenant, data, "clients.csv")
    except nurture.NurtureError:
        pass
    _nothing_private(ai_spy, tenant)


def test_the_clinic_language_does_not_open_a_door(db, tenant, someone, ai_spy):
    merge_settings(db, tenant, {"language": "fr"})
    a = actions.create_action(db, someone, "outreach", source="manual", channel="email")
    assert templates.write_action(db, a.id) == "ok" and a.draft_body.startswith("Bonjour Zephyrine,")
    assert ai_spy == []
