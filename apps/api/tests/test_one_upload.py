"""One upload for every page: a client file uploaded from Settings, Dormant patients or Nurture saves the clients and
visits once, labels dormant patients at once, fills Nurture, and fills the empty places on Today with drafts."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app import orchestration
from app.modules import actions, patients
from app.modules.clinic_services import ClinicService
from app.modules.nurture import NurtureJourney


def day(n: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%d/%m/%Y")


# A French visits export with no consent column, like Planity's.
PLANITY = ("Nom du client;E-Mail;Telephone;Nom prestation;Date du RDV;Venu\n"
           f"Marie DUPONT;marie@example.com;06 12 34 56 78;Soin visage hydratant;{day(20)};Oui\n"
           f"Paul MARTIN;paul@example.com;06 98 76 54 32;Épilation laser jambes;{day(400)};Oui\n").encode()


def _upload(db, tenant, data=PLANITY, consent=True, filename="export.csv"):
    return orchestration.import_client_file(db, tenant, "csv", "auto", data, filename=filename, consent=consent,
                                            user_email="owner@example.com")


def _by_email(db, tenant, email):
    return patients.find_patient_by_email(db, tenant.id, email)


def test_one_file_fills_dormant_nurture_and_today(db, tenant):
    r = _upload(db, tenant)
    assert r["read_by"] == "columns" and r["stats"]["appointments"] == 2
    assert r["segments"].get("dormant") == 1  # Paul: 400 days, labelled at once, no rules run needed
    assert _by_email(db, tenant, "paul@example.com").segment == "dormant"
    services = {s.name for s in db.scalars(select(ClinicService).where(ClinicService.tenant_id == tenant.id))}
    assert services == {"Soin visage hydratant", "Épilation laser jambes"}
    assert r["nurture"]["journeys"] == 2
    assert db.scalar(select(func.count()).select_from(NurtureJourney).where(NurtureJourney.tenant_id == tenant.id)) == 2
    today = actions.open_today_cards(db, tenant.id)  # Paul goes on Today as a draft to approve; nothing is sent
    assert [a.patient_id for a in today] == [_by_email(db, tenant, "paul@example.com").id] and r["today"] == 1
    assert today[0].status in ("pending_ai", "awaiting_approval")


def test_an_upload_later_the_same_day_fills_a_today_that_was_empty(db, tenant):
    """Today was opened in the morning with nobody dormant; the file uploaded after must still fill it."""
    from app.modules import rules

    rules.run_rules(db, tenant)
    assert actions.open_today_cards(db, tenant.id) == []
    _upload(db, tenant)
    assert len(actions.open_today_cards(db, tenant.id)) == 1
    _upload(db, tenant)  # the same file again: the same card, not a second one
    assert len(actions.open_today_cards(db, tenant.id)) == 1


def test_an_upload_prepares_todays_nurture_steps_once(db, tenant):
    """A client seen two days ago gets the thank-you draft at once, without pressing "Find who to contact today"."""
    data = ("Nom du client;E-Mail;Telephone;Nom prestation;Date du RDV;Venu\n"
            f"Léa ROUX;lea@example.com;06 11 22 33 44;Soin visage hydratant;{day(2)};Oui\n").encode()
    r = _upload(db, tenant, data)
    assert r["nurture"]["drafts"] == 1
    cards = db.scalars(select(actions.Action).where(actions.Action.tenant_id == tenant.id,
                                                    actions.Action.kind == "nurture_thanks")).all()
    assert len(cards) == 1 and cards[0].status in ("pending_ai", "awaiting_approval") and cards[0].sent_at is None
    assert _upload(db, tenant, data)["nurture"]["drafts"] == 0  # the same file again: no second thank-you


def test_the_consent_box_applies_to_new_clients_only(db, tenant):
    _upload(db, tenant, consent=False)
    marie = _by_email(db, tenant, "marie@example.com")
    assert not marie.sms_opt_in and not marie.email_opt_in  # no consent column, box not ticked
    more = PLANITY + f"Léa ROUX;lea@example.com;06 11 22 33 44;Soin visage hydratant;{day(5)};Oui\n".encode()
    r = _upload(db, tenant, more, consent=True)
    lea = _by_email(db, tenant, "lea@example.com")
    assert lea.sms_opt_in and lea.email_opt_in and r["stats"]["consent_confirmed"] == 1
    assert not _by_email(db, tenant, "marie@example.com").sms_opt_in  # known clients keep what they had


def test_the_same_file_twice_counts_visits_once(db, tenant):
    _upload(db, tenant)
    _upload(db, tenant)
    svc = db.scalar(select(ClinicService).where(ClinicService.tenant_id == tenant.id,
                                                 ClinicService.name == "Soin visage hydratant"))
    assert svc.visits == 1


def test_visits_under_other_column_names_are_not_saved_as_a_bare_client_list(db, tenant):
    """The known names see no visit date here and would read a client list; Nurture's matching finds the visits."""
    data = ("Nom complet,Courriel,Prestation,Date de passage\n"
            f"Marie Dupont,marie@example.com,Soin visage hydratant,{day(20)}\n").encode()
    r = _upload(db, tenant, data)
    assert r["read_by"] == "matching" and r["stats"]["appointments"] == 1 and r["nurture"]["journeys"] == 1
    assert r["ai_helped"] is False  # the AI is off in tests
    assert _by_email(db, tenant, "marie@example.com").visit_count == 1


# Planity's real layout: a category column, and titles inside the client name.
PLANITY_FULL = ("Nom du client;E-Mail;Telephone;Categorie prestation;Nom prestation;Date du RDV;Venu\n"
                f"Elsa Mme Konan;elsa@example.com;06 12 34 56 70;Soin Minceur Corps DEEP COLLAGEN BOOSTER;"
                f"Ventre - (20min);{day(10)};Oui\n"
                f"Mme TATIANA ROUX;tatiana@example.com;06 12 34 56 71;Soin Minceur Corps DEEP COLLAGEN BOOSTER;"
                f"Fesses, Culotte de cheval - (20min);{day(12)};Oui\n").encode()


def test_planity_names_lose_their_title_and_the_category_names_the_treatment(db, tenant):
    _upload(db, tenant, PLANITY_FULL)
    elsa, tatiana = _by_email(db, tenant, "elsa@example.com"), _by_email(db, tenant, "tatiana@example.com")
    assert (elsa.first_name, elsa.last_name) == ("Elsa", "Konan")
    assert (tatiana.first_name, tatiana.last_name) == ("Tatiana", "ROUX")
    visit = db.scalar(select(patients.Appointment).where(patients.Appointment.patient_id == elsa.id))
    assert visit.service_category == "Soin Minceur Corps DEEP COLLAGEN BOOSTER"
    families = set(db.scalars(select(NurtureJourney.family).where(NurtureJourney.tenant_id == tenant.id)))
    assert families == {"Soin Minceur Corps DEEP COLLAGEN BOOSTER"}  # never "Ventre" (belly) as the treatment


def test_gender_is_read_from_the_file_and_never_guessed(db, tenant):
    """Also for clients we know already, and without touching their consent."""
    _upload(db, tenant, consent=False)
    marie = _by_email(db, tenant, "marie@example.com")
    assert marie.gender is None and marie.sms_opt_in is False
    with_gender = PLANITY.decode().replace("Venu\n", "Venu;Genre\n").replace("Oui\n", "Oui;Femme\n", 1).encode()
    _upload(db, tenant, with_gender, consent=False)
    db.expire_all()
    assert _by_email(db, tenant, "marie@example.com").gender == "f" and _by_email(db, tenant, "paul@example.com").gender is None
    assert _by_email(db, tenant, "marie@example.com").sms_opt_in is False
    _upload(db, tenant, consent=False)  # an export without the column does not wipe it
    db.expire_all()
    assert _by_email(db, tenant, "marie@example.com").gender == "f"
    # a file whose columns have to be matched
    other = ("Nom complet,Courriel,Prestation,Date de passage,Sexe\n" f"Jean Petit,jean@example.com,Soin visage,{day(20)},H\n").encode()
    assert _upload(db, tenant, other)["read_by"] == "matching" and _by_email(db, tenant, "jean@example.com").gender == "m"
    assert [patients.normalize_gender(x) for x in ("Mme", "MONSIEUR", "Mr.", "autre", "", None)] == ["f", "m", "m", None, None, None]
