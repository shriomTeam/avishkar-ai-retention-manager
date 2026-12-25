"""Nurture: reading any export (French Planity-style Excel, semicolon CSV), intervals, journeys and the steps."""

import io
from datetime import date, datetime, timezone

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.modules import actions, templates
from app.modules.nurture import NurtureJourney, NurtureService, importer, intervals
from app.modules.nurture import service as nurture
from app.modules.patients import normalize_phone
from app.modules.tenancy import merge_settings

NOW = datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc)  # 10:00 in Paris

HEADERS = ["Salon", "Date du RDV", "Heure du RDV", "Date de prise de RDV", "Heure de prise de RDV", "Nom du client",
           "E-Mail", "Telephone", "Code postal", "Date anniversaire", "Genre", "Categorie prestation", "Nom prestation",
           "Duree prestation en minutes", "Prix prestation", "Collaborateur", "Venu"]
FACIAL_CAT = "Soins du Visage Coréen - KOREAN SKIN CARE"
ROWS = [
    # yesterday: a facial and an add-on -> one thank-you
    ["Studio", "2026-12-16", "17:00", "2026-12-10", "10:00", "Alice MARTIN", "alice@example.com", "+33612345678", None,
     "26-09-1998", "Femme", FACIAL_CAT, "Soin du Visage Coréen - Korean Skin Care - (45min)", "50", "130", "AMINA", "Oui"],
    ["Studio", "2026-12-16", "17:50", "2026-12-16", "16:56", "Alice MARTIN", "alice@example.com", "+33612345678", None,
     "26-09-1998", "Femme", FACIAL_CAT, "Option Luminothérapie LED - (15min)", "15", "30", "AMINA", "Oui"],
    # facial on 25 Nov: due 23 Dec, in 6 days -> reminder
    ["Studio", "2026-11-25", "11:00", "2026-11-20", "09:00", "Bruno Petit", "bruno@example.com", "06 11 22 33 44", None,
     None, "Homme", FACIAL_CAT, "Soin du Visage Coréen - Korean Skin Care - (45min)", "50", "130", "SHAUNA", "Oui"],
    # botox in August: long overdue -> reminder first
    ["Studio", "2026-08-20", "10:00", "2026-08-01", "09:00", "Mme Chloé DURAND", "chloe@example.com", "+33698765432",
     None, None, "Femme", "Injections", "Botox - front", "30", "300", "SHAUNA", ""],
    # facial in November and a booking next week -> nothing to send
    ["Studio", "2026-11-18", "12:00", "2026-11-10", "09:00", "Dina Roux", "dina@example.com", "+33600000001", None,
     None, "Femme", FACIAL_CAT, "Soin du Visage Coréen - Korean Skin Care - (45min)", "50", "130", "AMINA", "Oui"],
    ["Studio", "2026-12-21", "12:00", "2026-12-15", "09:00", "Dina Roux", "dina@example.com", "+33600000001", None,
     None, "Femme", FACIAL_CAT, "Soin du Visage Coréen - Korean Skin Care - (45min)", "50", "130", "AMINA", ""],
    # did not come -> no journey
    ["Studio", "2026-11-25", "15:00", "2026-11-20", "09:00", "Eva Blanc", None, "+33600000002", None, None, "Femme",
     FACIAL_CAT, "Soin du Visage Coréen - Korean Skin Care - (45min)", "50", "130", "AMINA", "Non"],
    # no date -> skipped
    ["Studio", None, None, None, None, "Fanny Noir", None, "+33600000003", None, None, "Femme", FACIAL_CAT,
     "Soin du Visage Coréen - Korean Skin Care - (45min)", "50", "130", "AMINA", "Oui"],
]


def planity_xlsx(rows=ROWS) -> bytes:
    wb = Workbook()
    stats = wb.active
    stats.title = "Statistiques prestations"
    stats.append(["Total prestation", "Total prestations", "Pris en salon", "Total des RDV"])
    stats.append(["Soin du Visage Coréen", "25", "4", "3250€"])
    detail = wb.create_sheet("Détails RDV")
    detail.append(HEADERS)
    for r in rows:
        detail.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture
def paris(db, tenant):
    tenant.timezone = "Europe/Paris"
    merge_settings(db, tenant, {"language": "fr"})
    return tenant


# ---------- reading files (no database) ----------

def test_finds_the_visit_sheet_and_maps_french_columns():
    table, sheets = importer.find_table(importer.read_file(planity_xlsx(), "export.xlsx"))
    assert table.sheet == "Détails RDV" and len(sheets) == 2
    m = table.mapping
    assert m["full_name"] == "Nom du client" and m["email"] == "E-Mail" and m["phone"] == "Telephone"
    assert m["service"] == "Nom prestation" and m["category"] == "Categorie prestation"
    assert m["visit_date"] == "Date du RDV" and m["visit_time"] == "Heure du RDV"
    assert m["booked_date"] == "Date de prise de RDV" and m["status"] == "Venu"
    assert m["price"] == "Prix prestation" and m["provider"] == "Collaborateur"
    assert m["first_name"] is None and m["last_name"] is None  # "Date anniversaire" or "Code postal" never map
    assert importer.missing_required(m) == []


def test_semicolon_csv_with_day_first_dates_and_other_column_names():
    csv = ("Prénom;Nom;Portable;Soin;Date;Statut\n"
           "julie;Moreau;06 12 34 56 78;Peeling;03/11/2026;Venue\n"
           "Marc;Dupont;0611111111;Peeling;25/11/2026;Annulé\n").encode("cp1252")
    table, _ = importer.find_table(importer.read_file(csv, "clients.csv"))
    m = table.mapping
    assert (m["first_name"], m["last_name"], m["phone"], m["service"], m["visit_date"], m["status"]) == (
        "Prénom", "Nom", "Portable", "Soin", "Date", "Statut")
    assert importer.date_order(table.column("Date"), "en") == "dmy"  # 25/11 can only be day first
    assert importer.parse_date("03/11/2026", "dmy")[0] == date(2026, 11, 3)


def test_french_consent_columns():
    csv = ("Client;Courriel;Portable;Soin réalisé;Date du soin;Présent;Accord SMS;Accepte les e-mails\n"
           "Julie MOREAU;julie@example.com;06 12 34 56 78;Peeling;03/11/2026;Oui;Oui;Non\n").encode()
    table, _ = importer.find_table(importer.read_file(csv, "clients.csv"))
    m = table.mapping
    assert (m["full_name"], m["email"], m["phone"], m["service"], m["visit_date"], m["status"]) == (
        "Client", "Courriel", "Portable", "Soin réalisé", "Date du soin", "Présent")
    assert (m["sms_opt_in"], m["email_opt_in"]) == ("Accord SMS", "Accepte les e-mails")


def test_us_export_is_month_first():
    csv = b"Client Name,Email,Service,Appointment Date\nAna Lee,ana@example.com,Botox,11/25/2026 09:45 AM\n"
    table, _ = importer.find_table(importer.read_file(csv, "us.csv"))
    assert importer.date_order(table.column(table.mapping["visit_date"]), "en") == "mdy"
    d, t = importer.parse_date("11/25/2026 09:45 AM", "mdy")
    assert d == date(2026, 11, 25) and t.hour == 9


@pytest.mark.parametrize("raw,first,last", [
    ("Tatiana NNOMO", "Tatiana", "NNOMO"), ("Elsa Mme Konan", "Elsa", "Konan"), ("Mme Sophie MARTIN", "Sophie", "MARTIN"),
    ("DUPONT Marie", "Marie", "DUPONT"), ("Martin, Sophie", "Sophie", "Martin"), ("Cher", "Cher", ""),
])
def test_split_name(raw, first, last):
    assert importer.split_name(raw) == (first, last)


def test_values():
    assert str(importer.parse_money("3250€")) == "3250"
    assert str(importer.parse_money("1 260,50 €")) == "1260.50"
    assert str(importer.parse_money("$1,260.50")) == "1260.50"
    assert importer.visit_status("Non", NOW, NOW) == "no_show"
    assert importer.visit_status("", datetime(2027, 1, 1, tzinfo=timezone.utc), NOW) == "booked"
    assert importer.visit_status("Oui", datetime(2026, 1, 1, tzinfo=timezone.utc), NOW) == "closed"
    assert normalize_phone("+33 6 12 34 56 78") == "+33612345678"
    assert normalize_phone("06 12 34 56 78") == "+33612345678"
    assert normalize_phone("+33 (0)6 12 34 56 78") == "+33612345678"
    assert normalize_phone("(602) 555-1234") == "+16025551234"


def test_the_ai_sees_column_names_and_kinds_but_no_cell():
    table, _ = importer.find_table(importer.read_file(planity_xlsx(), "x.xlsx"))
    prof = importer.column_profile(table)
    assert all(set(c) == {"header", "looks_like"} for c in prof)
    text = str(prof)
    for value in ("alice@example.com", "MARTIN", "Bruno", "06 11 22", "Soin du Visage"):
        assert value not in text, value


def test_interval_rules():
    assert intervals.rule_interval("Option Masque PDRN - (15min)")[0] is None
    assert intervals.rule_interval("Botox - front")[0] == 90
    assert intervals.rule_interval("Soin du Visage Coréen - Korean Skin Care - (45min)")[0] == 28
    assert intervals.rule_interval("Ventre - (20min)", "Soin Minceur Corps INDIBA")[0] == 14
    assert intervals.rule_interval("Soin intensive")[0] == intervals.DEFAULT_DAYS  # "iv" is not inside "intensive"
    assert intervals.family_for("Ventre - (20min)", None) == "Ventre"
    assert intervals.family_for("Ventre", "Soin Minceur Corps DEEP COLLAGEN BOOSTER avec la technologie Radio Fréquence "
                                "INDIBA / Bilan et Diagnostic Minceur (offerts)") == "Soin Minceur Corps DEEP COLLAGEN BOOSTER"


# ---------- the cycle (no database) ----------

CFG = {**nurture.DEFAULT_WORKFLOW, "dormant_days": 60}  # the clinic's "Dormant after" setting


def test_steps_follow_the_cycle():
    visit, due = date(2026, 11, 1), date(2026, 11, 29)
    step = lambda today, steps: nurture.next_step(today, visit, due, None, steps, CFG)  # noqa: E731
    assert step(date(2026, 11, 2), {}) == "thanks"
    thanks = {"thanks": {"at": "2026-11-02"}}
    assert step(date(2026, 11, 15), thanks) is None  # not due yet
    assert step(date(2026, 11, 22), thanks) == "reminder"  # 7 days before
    sent = {**thanks, "reminder": {"at": "2026-11-22"}}
    assert step(date(2026, 12, 1), sent) is None
    assert step(date(2026, 12, 6), sent) == "followup"  # 7 days after
    sent["followup"] = {"at": "2026-12-06"}
    assert step(date(2026, 12, 20), sent) == "call"  # 21 days after
    sent["call"] = {"at": "2026-12-20"}
    assert step(date(2027, 1, 5), sent) is None
    # booked: no reminder
    assert nurture.next_step(date(2026, 11, 22), visit, due, date(2026, 12, 1), thanks, CFG) is None
    assert nurture.stage_for(date(2026, 11, 22), visit, due, date(2026, 12, 1), CFG) == "rebooked"
    assert nurture.stage_for(date(2027, 3, 1), visit, due, None, CFG) == "lapsed"


# ---------- import and run (database) ----------

def _import(db, tenant, data=None, consent=True):
    data = data or planity_xlsx()
    prev = nurture.preview_file(db, tenant, data, "export.xlsx", use_ai=False)
    return nurture.import_file(db, tenant, data, "export.xlsx", sheet=prev["sheet"], mapping=prev["mapping"],
                               consent=consent, user_email="owner@example.com", now=NOW)


def _journeys(db, tenant):
    from app.modules.patients import Patient

    rows = db.execute(select(Patient.first_name, NurtureJourney).join(Patient, Patient.id == NurtureJourney.patient_id)
                      .where(NurtureJourney.tenant_id == tenant.id)).all()
    return {name: j for name, j in rows}


def test_import_learns_services_and_journeys(db, paris):
    res = _import(db, paris)
    assert res["stats"]["clients"] == 5 and res["stats"]["visits"] == 7 and res["stats"]["skipped"] == 1
    svc = {s.name: s for s in db.scalars(select(NurtureService).where(NurtureService.tenant_id == paris.id))}
    assert svc["Option Luminothérapie LED - (15min)"].is_addon and svc["Option Luminothérapie LED - (15min)"].interval_days is None
    assert svc["Botox - front"].interval_days == 90
    j = _journeys(db, paris)
    assert set(j) == {"Alice", "Bruno", "Chloé", "Dina"}  # Eva did not come
    assert j["Alice"].stage == "thanks" and j["Bruno"].stage == "due_soon" and j["Chloé"].stage == "overdue"
    assert j["Dina"].stage == "rebooked" and j["Bruno"].due_on == date(2026, 12, 23)
    assert j["Alice"].family == FACIAL_CAT


def test_run_creates_one_step_per_client_and_is_idempotent(db, paris):
    _import(db, paris)
    ids = nurture.run_nurture(db, paris, now=NOW)
    made = {a.kind: a for a in (actions.get_action(db, i) for i in ids)}
    assert set(made) == {"nurture_thanks", "nurture_reminder"} and len(ids) == 3  # Alice; Bruno and Chloé
    reminder = next(a for a in made.values() if a.kind == "nurture_reminder")
    assert reminder.meta["treatment"] and reminder.meta["due_on"] and reminder.source == "nurture"
    assert nurture.run_nurture(db, paris, now=NOW) == []  # same day again: nothing new


def test_french_reminder_comes_from_an_approved_template(db, paris):
    _import(db, paris)
    ids = nurture.run_nurture(db, paris, now=NOW)
    a = next(a for a in (actions.get_action(db, i) for i in ids) if a.meta.get("due_on") == "2026-12-23")
    assert templates.write_action(db, a.id) == "ok"
    assert a.template_id and a.draft_body.startswith("Bonjour Bruno,") and "{" not in a.draft_body
    assert "décembre" not in a.draft_body  # the date is for staff, on the card and in the call script
    assert a.drafts["email"]["subject"]


def test_a_new_visit_starts_a_new_cycle(db, paris):
    _import(db, paris)
    nurture.run_nurture(db, paris, now=NOW)
    old_reminder = actions.get_action(db, _journeys(db, paris)["Bruno"].steps["reminder"]["action_id"])
    later = NOW.replace(day=28)
    rebook = [["Studio", "2026-12-27", "11:00", None, None, "Bruno Petit", "bruno@example.com", "06 11 22 33 44", None,
               None, "Homme", FACIAL_CAT, "Soin du Visage Coréen - Korean Skin Care - (45min)", "50", "130", "SHAUNA", "Oui"]]
    data = planity_xlsx(rebook)
    prev = nurture.preview_file(db, paris, data, "export.xlsx", use_ai=False)
    assert prev["mapping_source"] == "saved"
    nurture.import_file(db, paris, data, "export.xlsx", sheet=None, mapping=prev["mapping"], consent=True,
                        user_email="o@example.com", now=later)
    j = _journeys(db, paris)["Bruno"]
    assert j.steps == {} and j.rebooked_at is not None and j.due_on == date(2027, 1, 24)
    assert old_reminder.status == "withdrawn"  # nobody approved it, and it is out of date now


def test_pausing_withdraws_the_unsent_card(db, paris):
    _import(db, paris)
    nurture.run_nurture(db, paris, now=NOW)
    j = _journeys(db, paris)["Bruno"]
    card = actions.get_action(db, j.steps["reminder"]["action_id"])
    assert card.status in ("pending_ai", "awaiting_approval")
    nurture.set_paused(db, paris, j.id, True)
    assert card.status == "withdrawn" and _journeys(db, paris)["Bruno"].stage == "paused"
    nurture.set_paused(db, paris, j.id, False)
    assert "reminder" not in _journeys(db, paris)["Bruno"].steps  # the withdrawn reminder can be made again


def test_a_cycle_that_ends_withdraws_its_unsent_card(db, paris):
    """A later export says the visit did not happen (or was never confirmed): the cycle goes, and so does its card."""
    from app.modules.patients import Appointment

    _import(db, paris)
    nurture.run_nurture(db, paris, now=NOW)
    j = _journeys(db, paris)["Bruno"]
    card = actions.get_action(db, j.steps["reminder"]["action_id"])
    assert card.status in ("pending_ai", "awaiting_approval")
    for a in db.scalars(select(Appointment).where(Appointment.patient_id == j.patient_id)):
        a.status = "other"
    nurture.refresh_journeys(db, paris, NOW)
    assert "Bruno" not in _journeys(db, paris) and card.status == "withdrawn"


def _client(db, tenant):
    from fastapi.testclient import TestClient

    from app.core.db import get_db
    from app.core.security import Principal, current_principal, require_owner
    from app.main import create_app
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    principal = Principal(owner.id, tenant.id, "owner", owner.email)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: principal
    app.dependency_overrides[require_owner] = lambda: principal
    return TestClient(app)


def test_nurture_cards_stay_on_the_nurture_page_and_can_be_edited_there(db, paris):
    _import(db, paris)
    ids = nurture.run_nurture(db, paris, now=NOW)
    for i in ids:
        templates.write_action(db, i)
    cards = [actions.get_action(db, i) for i in ids]
    assert cards and all(a.status == "awaiting_approval" for a in cards)
    c = _client(db, paris)

    today = c.get("/api/today").json()
    assert not {x["id"] for x in today["cards"]} & {str(i) for i in ids}  # Today lists only retention cards
    assert not set(today["bulk"]["ids"]) & {str(i) for i in ids}  # so "Send to everyone" never sends them
    assert today["counts"]["today"] == len(today["cards"])

    page = c.get("/api/nurture").json()
    on_page = {s["action_id"] for r in page["rows"] for s in r["steps"] if s.get("action_id")}
    assert {str(i) for i in ids} <= on_page  # they are on the Nurture page instead

    a = next(x for x in cards if x.kind == "nurture_reminder" and x.channel != "call")
    r = c.post(f"/api/actions/{a.id}/approve", json={"body": "Bonjour Bruno, votre séance approche. À bientôt !"})
    assert r.status_code == 200, r.text
    db.refresh(a)
    assert a.status in ("approved", "sent") and a.edited and "votre séance approche" in a.draft_body


def test_no_consent_means_one_call_instead_of_messages(db, paris):
    _import(db, paris, consent=False)
    ids = nurture.run_nurture(db, paris, now=NOW)
    made = [actions.get_action(db, i) for i in ids]
    assert {a.kind for a in made} == {"nurture_call"} and all(a.channel == "call" for a in made)
    assert len(made) == 2  # Bruno and Chloé; Alice gets no thank-you
    assert _journeys(db, paris)["Alice"].steps["thanks"]["skipped"] == "no consent"


def test_the_card_tells_the_call_not_a_message_when_there_is_no_consent(db, paris):
    """Before the run, a client without consent must not read "Next: Reminder": they will get the call instead."""
    _import(db, paris, consent=False)
    rows = {r["name"].split()[0]: r for r in nurture.overview(db, paris, now=NOW)["rows"]}
    assert rows["Bruno"]["no_consent"] and rows["Bruno"]["next_step"] == "call"
    assert rows["Alice"]["next_step"] is None  # no thank-you without consent


def test_with_consent_the_card_shows_the_message_step(db, paris):
    _import(db, paris, consent=True)
    rows = {r["name"].split()[0]: r for r in nurture.overview(db, paris, now=NOW)["rows"]}
    assert not rows["Bruno"]["no_consent"] and rows["Bruno"]["next_step"] == "reminder"


def test_staff_can_change_an_interval_and_the_workflow(db, paris):
    _import(db, paris)
    botox = db.scalar(select(NurtureService).where(NurtureService.tenant_id == paris.id, NurtureService.name == "Botox - front"))
    row = nurture.update_service(db, paris, botox.id, {"interval_days": 120})
    assert row["source"] == "staff" and _journeys(db, paris)["Chloé"].due_on == date(2026, 12, 18)
    steps = [dict(s) for s in nurture.DEFAULT_STEPS]
    steps[1]["days"] = 14
    cfg = nurture.save_workflow(db, paris, {"steps": steps})
    assert next(s for s in cfg["steps"] if s["id"] == "reminder")["days"] == 14


def _step(name, anchor, days, action="message", **kw):
    return {"name": name, "anchor": anchor, "days": days, "action": action, **kw}


@pytest.mark.parametrize("steps,error", [
    ([_step("A", "after_due", 7), _step("B", "after_due", 7)], "same day"),
    ([_step("", "after_due", 7)], "name"),
    ([_step("A", "after_due", 0)], "between"),
    ([_step("A", "sometime", 3)], "when"),
    ([_step(f"S{i}", "after_due", i + 1) for i in range(11)], "at most"),
])
def test_workflow_is_checked(db, paris, steps, error):
    with pytest.raises(nurture.NurtureError, match=error):
        nurture.save_workflow(db, paris, {"steps": steps})


def test_a_client_leaves_the_cycle_when_dormant():
    """No Nurture setting of its own: the clinic's "Dormant after" days, or 1.5x the treatment's interval if longer,
    but never before the last step (its day plus 3 days of rest)."""
    visit, due = date(2026, 11, 1), date(2026, 11, 29)  # every 28 days
    stage = lambda today, cfg: nurture.stage_for(today, visit, due, None, cfg)  # noqa: E731
    assert nurture.lapse_day(CFG, 28) == 32  # 60 days after the visit
    assert stage(date(2026, 12, 30), CFG) == "overdue" and stage(date(2026, 12, 31), CFG) == "lapsed"
    assert nurture.lapse_day({**CFG, "dormant_days": 120}, 28) == 92
    assert nurture.lapse_day(CFG, 90) == 45  # Botox every 90 days: dormant after 135 days, not 60
    assert nurture.lapse_day({**CFG, "dormant_days": 14}, 28) == 25  # the call 21 days after the due date still runs
    assert nurture.next_step(date(2027, 1, 1), visit, due, None, {"reminder": {"at": "2026-11-22"}}, CFG) is None


def test_the_daily_limit_is_kept_and_lapse_is_not_saved(db, paris):
    cfg = nurture.save_workflow(db, paris, {"daily_limit": 12, "lapse_days_after": 200})
    assert cfg["daily_limit"] == 12 and "lapse_days_after" not in paris.settings["nurture"]
    assert nurture.workflow(paris)["dormant_days"] == 60


def test_old_saved_settings_become_steps(db, paris):
    merge_settings(db, paris, {"nurture": {"thanks_enabled": False, "reminder_days_before": 10, "call_days_after": 30}})
    steps = {s["id"]: s for s in nurture.workflow(paris)["steps"]}
    assert not steps["thanks"]["enabled"] and steps["reminder"]["days"] == 10 and steps["call"]["days"] == 30


def test_added_and_removed_steps_change_the_cycle():
    cfg = {"steps": [
        _step("Thank-you", "after_visit", 1, id="thanks", enabled=True),
        _step("Aftercare check-in", "after_visit", 5, id="care", enabled=True),
        _step("Early note", "before_due", 14, id="early", enabled=True),
        _step("Reminder", "before_due", 3, id="reminder", enabled=True),
        _step("Call", "after_due", 10, "call", id="call", enabled=True),
    ], "dormant_days": 60, "daily_limit": 30}  # no follow-up: removed
    visit, due = date(2026, 11, 1), date(2026, 11, 29)
    step = lambda today, steps: nurture.next_step(today, visit, due, None, steps, cfg)  # noqa: E731
    assert step(date(2026, 11, 2), {}) == "thanks"
    done = {"thanks": {"at": "2026-11-02"}}
    assert step(date(2026, 11, 6), done) == "care"
    done["care"] = {"at": "2026-11-06"}
    assert step(date(2026, 11, 15), done) == "early"  # 14 days before the due date
    done["early"] = {"at": "2026-11-15"}
    assert step(date(2026, 11, 26), done) == "reminder"
    done["reminder"] = {"at": "2026-11-26"}
    assert step(date(2026, 12, 5), done) is None and step(date(2026, 12, 9), done) == "call"
    by_id = {s["id"]: s for s in cfg["steps"]}
    assert nurture.step_kind(by_id["care"], cfg) == "nurture_thanks"
    assert nurture.step_kind(by_id["early"], cfg) == "nurture_reminder"
    assert nurture.step_kind(by_id["reminder"], cfg) == "nurture_followup"
    assert nurture.stage_for(date(2026, 11, 16), visit, due, None, cfg) == "due_soon"  # due soon = 14 days here


def test_custom_step_carries_its_name_and_instructions(db, paris):
    _import(db, paris)
    steps = [dict(s) for s in nurture.DEFAULT_STEPS]
    steps[1].update(name="Rebooking nudge", instructions="Mention our new evening slots.")
    nurture.save_workflow(db, paris, {"steps": steps})
    ids = nurture.run_nurture(db, paris, now=NOW)
    a = next(a for a in (actions.get_action(db, i) for i in ids) if a.kind == "nurture_reminder")
    assert a.meta["step_name"] == "Rebooking nudge" and a.meta["instructions"] == "Mention our new evening slots."
    row = next(r for r in nurture.overview(db, paris, now=NOW)["rows"] if r["steps"] and r["steps"][-1]["step"] == "reminder")
    assert row["steps"][-1]["name"] == "Rebooking nudge"


def test_no_call_step_and_no_consent_means_nothing_is_sent(db, paris):
    _import(db, paris, consent=False)
    nurture.save_workflow(db, paris, {"steps": [s for s in nurture.DEFAULT_STEPS if s["id"] != "call"]})
    assert nurture.run_nurture(db, paris, now=NOW) == []


def test_overview(db, paris):
    _import(db, paris)
    nurture.run_nurture(db, paris, now=NOW)
    page = nurture.overview(db, paris, now=NOW)
    assert page["metrics"]["active"] == 4 and page["metrics"]["waiting_approval"] == 3
    alice = next(r for r in page["rows"] if r["name"].startswith("Alice"))
    assert alice["steps"][0]["step"] == "thanks" and alice["contact"]["sms"]


def test_bad_mapping_is_refused(db, paris):
    with pytest.raises(nurture.NurtureError, match="Service"):
        nurture.import_file(db, paris, planity_xlsx(), "x.xlsx", sheet=None, mapping={"full_name": "Nom du client"},
                            consent=False, user_email="o@example.com", now=NOW)


def test_the_today_filter_lists_who_needs_staff_today(db, paris):
    _import(db, paris)
    before = {r["name"].split()[0] for r in nurture.overview(db, paris, "today", now=NOW)["rows"]}
    assert before == {"Alice", "Bruno", "Chloé"}  # a step is due today for each; Dina is booked
    nurture.run_nurture(db, paris, now=NOW)
    page = nurture.overview(db, paris, "today", now=NOW)
    assert {r["name"].split()[0] for r in page["rows"]} == before  # now each has a draft waiting
    assert page["counts"]["today"] == 3


def test_prepare_makes_the_step_for_one_client_only(db, paris):
    _import(db, paris)
    bruno = _journeys(db, paris)["Bruno"]
    ids = nurture.run_nurture(db, paris, now=NOW, only=bruno.id)
    assert len(ids) == 1 and actions.get_action(db, ids[0]).patient_id == bruno.patient_id
    assert nurture.run_nurture(db, paris, now=NOW, only=bruno.id) == []  # nothing more for him today
    assert "reminder" not in (_journeys(db, paris)["Alice"].steps or {})


def test_a_call_can_be_logged_with_a_note_and_no_answer_keeps_it_open(db, paris):
    from app.modules.actions.service import mark_called

    _import(db, paris, consent=False)
    ids = nurture.run_nurture(db, paris, now=NOW)
    for i in ids:
        templates.write_action(db, i)
    call = actions.get_action(db, ids[0])
    assert call.kind == "nurture_call" and call.call_script  # the front desk gets a script
    mark_called(db, paris.id, call.id, "owner@example.com", "no_answer", note="Call back after 6pm")
    assert call.status == "awaiting_approval" and call.attempts == 1 and call.meta["call_note"] == "Call back after 6pm"
    mark_called(db, paris.id, call.id, "owner@example.com", "reached")
    assert call.status == "done" and call.call_outcome == "reached"
    row = next(r for r in nurture.overview(db, paris, now=NOW)["rows"] if any(s["action_id"] == str(call.id) for s in r["steps"]))
    step = next(s for s in row["steps"] if s["action_id"] == str(call.id))
    assert step["outcome"] == "reached" and step["note"] == "Call back after 6pm"


def test_prepare_makes_the_next_step_early_when_nothing_is_due_today(db, paris):
    _import(db, paris)
    bruno = _journeys(db, paris)["Bruno"]
    first = actions.get_action(db, nurture.run_nurture(db, paris, now=NOW, only=bruno.id)[0])
    assert first.kind == "nurture_reminder"
    first.status = "sent"  # the reminder went out; the follow-up is not due for days
    nxt = nurture.run_nurture(db, paris, now=NOW, only=bruno.id)
    assert len(nxt) == 1 and actions.get_action(db, nxt[0]).kind == "nurture_followup"  # staff chose to send it early
    page = {r["name"].split()[0]: r for r in nurture.overview(db, paris, now=NOW)["rows"]}
    assert page["Bruno"]["prepare_step"] is None  # a draft is waiting: nothing more to prepare
    assert page["Dina"]["prepare_step"] in (None, "thanks")  # booked: never a reminder


def test_prepare_keeps_the_consent_rule(db, paris):
    _import(db, paris, consent=False)
    bruno = _journeys(db, paris)["Bruno"]
    made = actions.get_action(db, nurture.run_nurture(db, paris, now=NOW, only=bruno.id)[0])
    assert made.kind == "nurture_call" and made.channel == "call"


def test_the_kind_list_actions_uses_matches_nurture(db):
    """actions cannot import nurture (nurture imports actions), so the tuple is repeated. Keep the two the same."""
    assert set(actions.NURTURE_KINDS) == set(nurture.KINDS)


def test_cycle_steps_are_approved_on_nurture_and_never_shown_in_today(db, paris):
    """Today is the dormant list. A thank-you or a due reminder is for a client who was just here, so it stays
    on the Nurture page, whatever the clinic's "Dormant after (days)" is."""
    from fastapi.testclient import TestClient

    from app.core.db import get_db
    from app.core.security import Principal, current_principal, require_owner
    from app.main import create_app
    from app.modules.tenancy import list_users

    _import(db, paris)
    cards = nurture.run_nurture(db, paris, now=NOW)
    assert cards  # the cycle made some steps
    for a in (actions.get_action(db, i) for i in cards):
        a.status, a.draft_body = "awaiting_approval", a.draft_body or "Hello"

    owner = list_users(db, paris.id)[0]
    principal = Principal(owner.id, paris.id, "owner", owner.email)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: principal
    app.dependency_overrides[require_owner] = lambda: principal
    body = TestClient(app).get("/api/today").json()
    assert [c for c in body["cards"] if c["kind"] in actions.NURTURE_KINDS] == []
    assert body["counts"]["today"] == len([c for c in body["cards"]])
    assert len(nurture.overview(db, paris, now=NOW)["rows"]) > 0  # still waiting on the Nurture page
