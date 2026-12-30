"""A patient's data requests. Anonymising: identifiers gone everywhere, figures unchanged, and no later import brings
the person back. Downloading their data. Names left in the activity log."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app import orchestration
from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.main import create_app
from app.modules import actions, audit, outreach, patients, reports
from app.modules.actions import Action
from app.modules.outreach import Message
from app.modules.patients import Appointment, Patient, Suppression
from app.modules.sync import IngestEvent
from app.modules.translation import Translation

NOW = datetime.now(timezone.utc)
PRIVATE = ("Zelda", "Quartz", "zelda@example.com", "6025550100", "secret note")
CLIENTS = ("Client ID,First Name,Last Name,Email,Phone,SMS consent\n"
           "Z1,Zelda,Quartz,zelda@example.com,+16025550100,yes\n"
           "K1,Kai,Brook,kai@example.com,+16025550177,yes\n")
# No appointment id column: the appointment id is built from the client's id.
VISITS = ("Client ID,First Name,Last Name,Email,Date,Service,Status,Price,Booked On\n"
          "Z1,Zelda,Quartz,zelda@example.com,2026-01-10 10:00,Facial,completed,120,2026-01-02\n")


def _client(db, tenant, role="owner"):
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: Principal(owner.id, tenant.id, role, owner.email)
    return TestClient(app)


@pytest.fixture
def client(db, tenant):
    return _client(db, tenant)


def _up(db, tenant, csv):
    return orchestration.import_client_file(db, tenant, "csv", "auto", csv.encode(), filename="f.csv",
                                            consent=False, user_email="owner@example.com")


def _people(db, tenant):
    db.expire_all()
    return list(db.scalars(select(Patient).where(Patient.tenant_id == tenant.id)))


def _zelda(db, tenant):
    return next(p for p in _people(db, tenant) if p.first_name == "Zelda")


def _anonymise(client, p):
    r = client.post(f"/api/patients/{p.id}/anonymise", json={"confirm": True})
    assert r.status_code == 200, r.text
    return r.json()["anonymised"]


def _dump(db, tenant) -> str:
    """Every row of the clinic in every table that has one, as text."""
    db.flush()
    tables = db.execute(text("select table_name from information_schema.columns where table_schema = 'retention' "
                             "and column_name = 'tenant_id' group by table_name")).scalars().all()
    return "\n".join(str(r) for t in tables if t != "users" for r in db.execute(
        text(f"select to_jsonb(x)::text from retention.{t} x where tenant_id = :t"), {"t": tenant.id}).scalars())


def _history(db, tenant):
    """A patient with a sent text, a reply, a booking, call notes, a cached translation and a webhook delivery."""
    _up(db, tenant, CLIENTS)
    _up(db, tenant, VISITS)
    p = _zelda(db, tenant)
    sent = actions.create_action(db, p, "reactivation", source="manual", channel="sms", context="Zelda likes mornings")
    sent.status, sent.sent_at, sent.draft_body = "done", NOW - timedelta(days=5), "Hi Zelda, come back"
    sent.meta = {"call_note": "secret note"}
    db.add(Message(tenant_id=tenant.id, patient_id=p.id, action_id=sent.id, channel="sms", direction="out",
                   body="Hi Zelda, come back", provider="spy", status="delivered", error="bad number +16025550100"))
    db.add(Message(tenant_id=tenant.id, patient_id=p.id, channel="sms", direction="in", provider="spy",
                   body="It is Zelda Quartz, yes", status="processed", sentiment="positive"))
    patients.upsert_appointment(db, tenant.id, "csv", "later", patient_id=p.id, service_name="Facial",
                                start_at=NOW + timedelta(days=3), booked_at=NOW - timedelta(days=4), status="booked")
    waiting = actions.create_action(db, p, "recall", source="manual", channel="sms")
    waiting.status, waiting.draft_body = "awaiting_approval", "Zelda, see you soon?"
    db.add(Translation(tenant_id=tenant.id, lang="fr", source_hash="x" * 64, text="Bonjour Zelda"))
    db.add(IngestEvent(tenant_id=tenant.id, provider="zenoti", pipe="webhook", dedupe_key="hook-1", status="failed",
                       payload={"guest": {"first_name": "Zelda", "mobile": "(602) 555-0100"}}, error="no Zelda"))
    db.flush()
    reports.attribute_outcomes(db, tenant.id)
    return p, waiting


def test_no_identifier_is_left_and_the_figures_stay(db, tenant, client):
    p, waiting = _history(db, tenant)
    before = reports.summary(db, tenant.id, 30)
    assert before["metrics"]["bookings"] == 1
    assert any(v in _dump(db, tenant) for v in PRIVATE)

    assert _anonymise(client, p) == [str(p.id)]

    dump = _dump(db, tenant)
    for value in PRIVATE:
        assert value not in dump, value
    reports.attribute_outcomes(db, tenant.id)
    assert reports.summary(db, tenant.id, 30) == before
    db.refresh(p)
    db.refresh(waiting)
    assert p.full_name == "Anonymised patient" and waiting.status == "withdrawn"
    assert patients.suppression(db, p.id) == "erasure"
    assert len(db.scalars(select(Appointment).where(Appointment.patient_id == p.id)).all()) == 2
    assert client.get(f"/api/patients/{p.id}/timeline").json()["patient"]["anonymised"] is True
    assert actions.create_action(db, p, "recall", source="manual") is None
    assert str(p.id) not in {r["patient_id"] for r in client.get("/api/conversations").json()}


def test_owner_only_and_confirmed(db, tenant, client):
    p, _ = _history(db, tenant)
    url = f"/api/patients/{p.id}/anonymise"
    staff = _client(db, tenant, role="staff")
    assert staff.get(url).status_code == 403 and staff.post(url, json={"confirm": True}).status_code == 403
    assert client.post(url, json={}).status_code == 422
    assert _zelda(db, tenant).email == "zelda@example.com"  # nothing happened yet
    _anonymise(client, p)
    assert client.post(url, json={"confirm": True}).status_code == 409


def test_uploading_the_files_again_brings_nothing_back(db, tenant, client):
    p, _ = _history(db, tenant)
    _anonymise(client, p)
    count = (len(_people(db, tenant)), len(db.scalars(select(Appointment)).all()))
    for csv in (CLIENTS, VISITS, CLIENTS):
        result = _up(db, tenant, csv)
        assert result["stats"]["anonymised_skipped"] == 1, result
    assert (len(_people(db, tenant)), len(db.scalars(select(Appointment)).all())) == count
    dump = _dump(db, tenant)
    assert "Zelda" not in dump and "zelda@example.com" not in dump


@pytest.mark.parametrize("row", [
    "NEW-9,Zelda,Quartz,zelda@example.com,",        # another ID, same name and email
    "NEW-9,QUARTZ,Zélda,,(602) 555-0100",           # same name written differently, same phone
    "Z1,,,,",                                       # the same ID and nothing else
])
def test_the_same_person_under_another_row_is_skipped(db, tenant, client, row):
    _up(db, tenant, CLIENTS)
    _anonymise(client, _zelda(db, tenant))
    stats = _up(db, tenant, f"Client ID,First Name,Last Name,Email,Phone\n{row}\n")["stats"]
    assert stats["anonymised_skipped"] == 1 and len(_people(db, tenant)) == 2


def test_same_email_under_another_name_is_imported_as_do_not_contact(db, tenant, client):
    _up(db, tenant, CLIENTS)
    _anonymise(client, _zelda(db, tenant))
    stats = _up(db, tenant, "Client ID,First Name,Last Name,Email,SMS consent\nR1,Rune,Quill,zelda@example.com,yes\n")["stats"]
    rune = next(p for p in _people(db, tenant) if p.first_name == "Rune")
    assert stats["do_not_contact"] == 1 and patients.suppression(db, rune.id) == "clinic_flag"
    assert outreach.check_eligibility(db, tenant, rune, "email", NOW) == "do_not_contact"


def test_the_column_matching_upload_cannot_bring_them_back_either(db, tenant, client):
    from app.modules import nurture

    _up(db, tenant, CLIENTS)
    _anonymise(client, _zelda(db, tenant))
    data = ("Nom du client,Email,Nom prestation,Date du RDV\n"
            "Zelda Quartz,zelda@example.com,Facial,10/01/2026\n").encode()
    plan = nurture.preview_file(db, tenant, data, "f.csv", use_ai=False)
    result = nurture.import_file(db, tenant, data, "f.csv", sheet=plan["sheet"], mapping=plan["mapping"], consent=True,
                                 user_email="owner@example.com")
    assert result["stats"]["anonymised_skipped"] == 1
    assert len(_people(db, tenant)) == 2 and "Zelda" not in _dump(db, tenant)


def test_the_owner_chooses_which_other_records_go(db, tenant, client):
    _up(db, tenant, CLIENTS)
    twin = patients.upsert_patient(db, tenant.id, "nurture", "t", first_name="Zelda", last_name="Quartz",
                                   email="ZELDA@example.com")
    partner = patients.upsert_patient(db, tenant.id, "nurture", "u", first_name="Ari", last_name="Quartz",
                                      phone="+16025550100")
    p = next(x for x in _people(db, tenant) if x.first_name == "Zelda" and x.phone)
    plan = client.get(f"/api/patients/{p.id}/anonymise").json()
    assert plan["patient"]["email"] == "zelda@example.com"
    assert {(r["name"], r["email"], r["phone"], r["suggested"]) for r in plan["records"]} == {
        ("Zelda Quartz", "ZELDA@example.com", None, True), ("Ari Quartz", None, "+16025550100", False)}
    r = client.post(f"/api/patients/{p.id}/anonymise", json={"confirm": True, "include": [str(twin.id)]})
    assert set(r.json()["anonymised"]) == {str(p.id), str(twin.id)}
    db.refresh(partner)
    assert partner.anonymised_at is None and partner.phone == "+16025550100"


def test_a_father_and_son_with_one_name_and_phone_stay_two_people(db, tenant, client):
    father = patients.upsert_patient(db, tenant.id, "csv", "f", first_name="John", last_name="Smith",
                                     email="john.sr@example.com", phone="+16025550100")
    son = patients.upsert_patient(db, tenant.id, "csv", "s", first_name="John", last_name="Smith",
                                  email="john.jr@example.com", phone="+16025550100")
    records = client.get(f"/api/patients/{father.id}/anonymise").json()["records"]
    assert [(r["email"], r["suggested"]) for r in records] == [("john.jr@example.com", False)]
    assert _anonymise(client, father) == [str(father.id)]
    db.refresh(son)
    assert son.anonymised_at is None and son.email == "john.jr@example.com"
    # and a later file that names the son as a new client still brings him in, though not to be contacted
    assert patients.erased_match(db, tenant.id, "nurture", "new", "John", "Smith", "john.jr@example.com",
                                 "+16025550100") == "contact"
    assert patients.erased_match(db, tenant.id, "nurture", "new", "John", "Smith", "john.sr@example.com",
                                 "+16025550100") == "same"
    assert patients.erased_match(db, tenant.id, "nurture", "new", "John", "Smith", None, "+16025550100") == "same"


def test_only_related_records_can_be_included(db, tenant, client, make_patient):
    p = make_patient(phone="+16025550111", email="a@example.com")
    stranger = make_patient(phone="+16025550222", email="b@example.com")
    r = client.post(f"/api/patients/{p.id}/anonymise", json={"confirm": True, "include": [str(stranger.id)]})
    db.expire_all()
    assert r.status_code == 422 and p.anonymised_at is None and stranger.anonymised_at is None


def test_audit_entries_hold_no_name_and_show_the_current_one(db, tenant, client, make_patient):
    p = make_patient(first_name="Zelda", last_name="Quartz")
    actions.create_action(db, p, "reactivation", source="manual", channel="sms")
    db.flush()
    stored = [e.summary for e in audit.for_patient(db, tenant.id, p.id, ["action_created"])]
    assert stored and not any("Zelda" in s for s in stored)

    def shown():
        return [e["summary"] for e in client.get("/api/audit").json() if e["event_type"] == "action_created"]

    assert shown()[0].startswith("Zelda Quartz - ")
    assert "Zelda Quartz - " in client.get("/api/audit/export.csv").text
    assert db.scalar(select(Action).where(Action.patient_id == p.id)) is not None
    _anonymise(client, p)
    assert shown()[0].startswith("Anonymised patient - ")
    assert "Zelda" not in client.get("/api/audit/export.csv").text


def test_wording_shared_with_the_platform_goes_too(db, tenant, client):
    _up(db, tenant, CLIENTS)
    p = _zelda(db, tenant)
    a = actions.create_action(db, p, "reactivation", source="manual", channel="sms", cooldown_days=0)
    db.add(actions.MessageFeedback(tenant_id=tenant.id, action_id=a.id, template_id=uuid.uuid4(), decision="edited",
                                   reason="tone", subject="Hello", body="See you after your secret note"))
    db.flush()
    _anonymise(client, p)
    db.expire_all()
    row = db.scalar(select(actions.MessageFeedback).where(actions.MessageFeedback.action_id == a.id))
    assert (row.decision, row.reason, row.subject, row.body) == ("edited", "tone", None, None)


def test_download_has_that_patient_and_nobody_else(db, tenant, client):
    p, _ = _history(db, tenant)
    r = client.get(f"/api/patients/{p.id}/data")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    d = r.json()
    assert d["profile"]["email"] == "zelda@example.com"
    assert d["appointments"] and d["messages"] and d["cards"] and d["activity_log"]
    assert "Kai" not in r.text and "kai@example.com" not in r.text
    assert any(e.event_type == "data_downloaded" for e in audit.all_for_patient(db, tenant.id, p.id))


def test_nothing_to_download_once_anonymised(db, tenant, client):
    p, _ = _history(db, tenant)
    _anonymise(client, p)
    assert client.get(f"/api/patients/{p.id}/data").status_code == 409


# The same phone as Zelda, in files with no client id column.
ALONE = "First Name,Last Name,Phone,SMS consent\nZelda,Quartz,+16025550100,yes\n"
RELATIVE = "First Name,Last Name,Phone,SMS consent\nNoa,Quartz,+16025550100,yes\n"
RELATIVE_VISIT = "First Name,Last Name,Phone,Date,Service\nNoa,Quartz,+16025550100,2026-02-01 10:00,Peel\n"


@pytest.mark.parametrize("file", [RELATIVE, RELATIVE_VISIT])
def test_a_relative_in_a_file_without_ids_is_imported_as_do_not_contact(db, tenant, client, file):
    _up(db, tenant, ALONE)
    _anonymise(client, _zelda(db, tenant))
    _up(db, tenant, file)
    noa = next(p for p in _people(db, tenant) if p.first_name == "Noa")
    assert db.scalar(select(Suppression.id).where(Suppression.patient_id == noa.id, Suppression.lifted_at.is_(None)))
    _up(db, tenant, ALONE)  # the anonymised person still stays away
    assert not [p for p in _people(db, tenant) if p.first_name == "Zelda"]


def test_a_blank_consent_cell_keeps_the_consent_and_no_removes_it(db, tenant):
    _up(db, tenant, CLIENTS)
    assert _zelda(db, tenant).sms_opt_in
    header = "Client ID,First Name,Last Name,Email,Phone,SMS consent\n"
    row = "Z1,Zelda,Quartz,zelda@example.com,+16025550100,"
    _up(db, tenant, header + row + "\n" + "N1,New,Client,new@example.com,+16025550123,\n")
    assert _zelda(db, tenant).sms_opt_in
    assert not next(p for p in _people(db, tenant) if p.first_name == "New").sms_opt_in
    _up(db, tenant, header + row + "no\n")
    assert not _zelda(db, tenant).sms_opt_in


def test_a_name_left_by_the_old_version_is_removed_and_new_entries_are_kept(db, tenant, make_patient):
    p = make_patient()
    # The test database has no migrations: add the block on edits as they do.
    db.execute(text("create function retention.no_change() returns trigger as $$ begin raise exception "
                    "'audit_events is append-only'; end $$ language plpgsql"))
    db.execute(text("create trigger audit_events_no_change before update or delete on retention.audit_events "
                    "for each row execute function retention.no_change()"))
    old = audit.AuditEvent(tenant_id=tenant.id, patient_id=p.id, event_type="send_failed", status="escalated",
                           actor_type="system", summary="Zelda Quartz - SMS approved",
                           meta={"reason": "+1 602 555 0100 refused", "channel": "sms"})
    db.add(old)
    new = audit.record(db, tenant.id, "skip", "action skipped - other", patient_id=p.id)
    db.flush()
    assert audit.scrub_names(db) >= 1
    db.refresh(old)
    db.refresh(new)
    assert old.summary == "SMS approved" and old.meta == {"channel": "sms"}
    assert new.summary == "action skipped: other"
    assert audit.scrub_names(db) == 0
    with pytest.raises(Exception, match="append-only"):  # the log refuses edits again
        old.summary = "changed"
        db.flush()
