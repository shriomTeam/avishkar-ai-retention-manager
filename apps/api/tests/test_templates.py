"""The template pool: segments, the ladder, checks, versions, choosing a template, and the last check before sending."""

import itertools
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import get_db
from app.core.security import ADMIN_COOKIE_NAME, Principal, create_admin_token, current_principal
from app.main import create_app
from app.modules import actions, brand, nurture, outreach, patients, rules, templates
from app.modules.ai_agent import TemplateDraft, TemplateSpec
from app.modules.templates import MessageTemplate, TemplateJob, checks, segments
from app.modules.templates import service as pool
from app.modules.templates.starters import STARTERS
from app.modules.tenancy import merge_settings

NOW = datetime(2026, 11, 28, 19, 0, tzinfo=timezone.utc)  # 12:00 in Phoenix: not quiet hours


def at(db):
    """The admin address of this clinic's messages."""
    return f"/api/admin/clinics/{db.info['clinic']}/templates"


def ask_ai(db, **kw):
    """Prepare a request and send it, as the page does in two steps."""
    return pool.run_job(db, db.info["clinic"], pool.prepare_job(db, db.info["clinic"], **kw).id)


@pytest.fixture(autouse=True)
def _clinic(db, tenant):
    """The clinic whose messages the helpers below work on."""
    db.info["clinic"] = tenant.id


@pytest.fixture
def visited(db, tenant, make_patient):
    """A patient with visits. Newest first: (days ago, service)."""
    def _make(*visits, provider="Dr Moreau", **kw):
        p = make_patient(**kw)
        for days, service in visits:
            patients.upsert_appointment(db, tenant.id, "test", uuid.uuid4().hex[:10], patient_id=p.id, service_name=service,
                                        provider_name=provider, start_at=NOW - timedelta(days=days), status="closed")
        patients.recompute_stats(db, tenant.id, NOW)
        db.refresh(p)
        return p

    return _make


def add(db, level, key, body, *, channel="sms", purpose="reactivation", language="en", subject=None, approve=True):
    t = pool.create(db, db.info["clinic"], purpose=purpose, channel=channel, language=language, level=level, key=key, subject=subject, body=body, by="a@x.com")
    if approve:
        pool.approve(db, db.info["clinic"], t.id, "a@x.com")
    return t


def card(db, patient, kind="outreach", channel="sms", **kw):
    a = actions.create_action(db, patient, kind, source="manual", channel=channel, **kw)
    templates.write_action(db, a.id, NOW)
    return a


def only(db, *keep):
    """Take every other approved template out of the pool."""
    for t in db.scalars(select(MessageTemplate).where(MessageTemplate.status == "approved")):
        if t.id not in {k.id for k in keep}:
            t.status = "retired"
    db.flush()


FACIAL = "Hi {first_name}, your skin may enjoy another {treatment_name} at {clinic_name}. Shall we plan a visit?"


# ---------- segments ----------

@pytest.mark.parametrize("service, category, code", [
    ("Botox - front", None, "antiwrinkle"), ("Toxine botulique", None, "antiwrinkle"), ("Forfait visage", "Botox", "antiwrinkle"),
    ("Acide hyaluronique lèvres", None, "filler"), ("Forfait Marie", None, "other"), ("Comblement des sillons", None, "filler"), ("Soin du Visage Coréen", None, "facial"),
    ("Épilation laser aisselles", None, "laser_hair_removal"), ("Épilation maillot", None, "waxing"), ("Massage relaxant", None, "massage"),
    ("Semaglutide weekly", None, "weight_loss"), ("Soin intensive", None, "other"), ("Option Masque LED", None, None), ("", None, None)])
def test_a_service_name_becomes_one_of_a_fixed_list(service, category, code):
    assert segments.treatment_code(service, category) == code


def test_the_ladder_goes_from_the_exact_segment_to_the_universal_one():
    t = segments.traits("facial", NOW - timedelta(days=200), 3, True, NOW)
    assert segments.ladder(t) == [(1, "facial|6-9m|t2|injector"), (2, "facial|6-9m|t2"), (3, "skin|6-9m"), (4, "skin"), (5, "universal")]
    assert segments.ladder(segments.traits(None, None, 0, False, NOW)) == [(5, "universal")]
    # Every set of criteria a patient can meet has its own key and its own rank, so there is always one winner.
    svc, grp, who = segments.own_id("Glow"), segments.own_id("Face care"), segments.own_id("Dr Moreau")
    t = segments.traits("facial", NOW - timedelta(days=200), 3, True, NOW, service=svc, group=grp, staff=who, gender="f", spend=500, missed=True, when="weekend")
    every = [segments.segment(**w, window=x[0], tier=x[1], injector=x[2], staff=x[3], gender=x[4], spend=x[5], missed=x[6], when=x[7])
             for w in ({"service": svc}, {"group": grp}, {"treatment": "facial"}, {"category": "skin"}, {})
             for x in itertools.product(("6-9m", None), ("t2", None), (True, False), (who, None), ("f", None), (500, 100, None), (True, False), ("weekend", None))
             if not (x[2] and x[3])]
    assert len(set(every)) == len(every) == len({segments.rank(*k) for k in every}) and all(segments.fits(t, *k) for k in every)
    assert all(len(key) <= 160 for _, key in every)
    ranks = [segments.rank(*k) for k in segments.ladder(t)]
    assert ranks[0][0] == 2 and ranks[-1] == min(ranks)  # the wide ones come last


@pytest.mark.parametrize("level, key", [(1, "facial|6-9m|t2"), (2, "Ana|6-9m|t2"), (3, "skin|2026-01-01"), (4, "Ana"), (5, "x"), (0, "skin"),
                                        (4, "skin|any"), (3, "skin|6-9m|any"), (2, "facial|any"), (4, "any|any|any"), (4, "any|Ana|any"), (3, "c:Ana|any|t1"),
                                        (2, "s:Ana|any|any"), (4, "any|any|any|staff=Dr X"), (4, "any|any|any|gender=x"), (4, "any|any|any|spend=lots"),
                                        (4, "any|any|any|spend=0"), (4, "any|any|any|missed=no"), (4, "any|any|any|name=Ana"), (4, "||"), (4, "any|any|any|when=weekend|gender=f")])
def test_a_made_up_segment_is_refused(level, key):
    with pytest.raises(ValueError):
        segments.parse_key(level, key)


def test_a_sensitive_treatment_is_never_named():
    for code, info in segments.TREATMENTS.items():
        if info.sensitive:
            assert (segments.treatment_name(code, "en"), segments.treatment_name(code, "fr")) == ("treatment", "soin"), code


# ---------- the automatic checks ----------

def test_every_starter_passes_the_checks_and_covers_every_purpose():
    for s in STARTERS:
        assert checks.problems(subject=s["subject"], body=s["body"], channel=s["channel"], language=s["language"]) == [], s["body"]
    have = {(s["purpose"], s["language"], s["channel"]) for s in STARTERS}
    assert have == {(p, lang, ch) for p in set(pool.PURPOSES.values()) for lang in ("en", "fr") for ch in ("sms", "email", "call")}
    for p, lang, ch in have:  # at least one that any clinic can use, with no booking link and no visit date on record
        need = {"first_name", "clinic_name", "treatment_name"} | ({"review_link"} if p == "review" and ch != "call" else set())
        assert any(set(checks.slots_in(s["subject"], s["body"])) <= need for s in STARTERS if (s["purpose"], s["language"], s["channel"]) == (p, lang, ch))


@pytest.mark.parametrize("body, why", [
    ("Hi {first_name}, time for Botox at {clinic_name}. Shall we plan it?", "prescription medicine"),
    ("Hi {first_name}, call {phone} at {clinic_name} and we will help you.", "Unknown detail"),
    ("Hi Ana, we miss you at {clinic_name}. Will you come and see us?", "by name"),
    ("Hi {first_name}, we would love to see you again for your visit.", "sender is missing"),
    ("Hi {first_name}, book for 20 March at {clinic_name} if you can.", "digit"),
    ("Hi {first_name}, results are guaranteed at {clinic_name} for you.", "medical claim"),
    ("Hi {first_name}, enjoy a free facial at {clinic_name} with your visit.", "offer"),
    ("Hi {first_name}, see you at {clinic_name} and reply STOP to opt out.", "opt-out"),
    ("Hi {first_name}, book at www.example.com with {clinic_name} for you.", "link"),
    ("Bonjour {first_name}, votre visite chez {clinic_name} est pour nous une joie.", "English"),
    ("Hi {first_name, we would love to see you at {clinic_name} again.", "curly brace"),
    ("Hi {first_name}, " + "we would love to see you again " * 9 + "at {clinic_name}.", "Longer than"),
])
def test_a_bad_text_never_enters_the_pool(db, body, why):
    assert any(why in p for p in checks.problems(subject=None, body=body, channel="sms", language="en"))
    with pytest.raises(templates.TemplateError):
        add(db, 5, "universal", body)


def test_a_near_copy_is_refused(db):
    add(db, 4, "skin", FACIAL)
    with pytest.raises(templates.TemplateError, match="Almost the same"):
        add(db, 4, "skin", FACIAL.replace("another", "one more"))


# ---------- choosing ----------

def test_the_most_specific_approved_template_wins_and_it_steps_down(db, visited):
    p = visited((200, "Soin du visage"), (260, "Soin du visage"))
    t4 = add(db, 4, "skin", FACIAL)
    t2 = add(db, 2, "facial|6-9m|t2", "Hi {first_name}, the team at {clinic_name} would be happy to welcome you back for a visit.")
    waiting = add(db, 1, "facial|6-9m|t2|injector", "Hi {first_name}, {injector_name} at {clinic_name} would be glad to see you again.", approve=False)
    a = card(db, p)
    assert (a.template_id, a.template_level) == (t2.id, 2)  # level 1 is not approved, so it is not there
    pool.retire(db, db.info["clinic"], t2.id)
    a.status = "pending_ai"
    templates.write_action(db, a.id, NOW)
    assert (a.template_id, a.template_level) == (t4.id, 4) and "another facial at" in a.draft_body
    pool.approve(db, db.info["clinic"], waiting.id, "a@x.com")
    a.status = "pending_ai"
    templates.write_action(db, a.id, NOW)
    assert a.template_level == 1 and "Dr Moreau" in a.draft_body


def test_a_template_is_skipped_when_the_patient_lacks_a_slot(db, tenant, visited, make_patient):
    booking = next(t for t in db.scalars(select(MessageTemplate).where(MessageTemplate.status == "approved"))
                   if t.purpose == "reactivation" and t.channel == "sms" and t.language == "en" and "booking_link" in t.required_slots)
    a = card(db, visited((200, "Facial")))
    assert a.template_id != booking.id  # the clinic has no booking link
    merge_settings(db, tenant, {"booking_url": "https://book.example.com/x"})
    only(db, booking)
    b = card(db, visited((200, "Facial")))
    assert b.template_id == booking.id and "https://book.example.com/x" in b.draft_body and "7 months" in b.draft_body
    c = card(db, make_patient())  # never visited: no {time_since_visit}
    assert c.template_id is None and c.block_reason == "no_template"


def test_a_sensitive_treatment_is_called_treatment_in_the_message(db, visited):
    add(db, 4, "injectables", FACIAL)
    a = card(db, visited((100, "Botox - front")))
    assert "another treatment at" in a.draft_body and "otox" not in a.draft_body


def test_weight_loss_visits_are_never_the_subject_of_outreach(db, visited):
    a = card(db, visited((100, "Semaglutide weekly"), (150, "Hydrafacial")))
    p = patients.visit_facts(db, a.tenant_id, NOW, a.patient_id)[a.patient_id]
    assert pool._visit(p, pool.get_tenant(db, a.tenant_id), NOW).traits.treatment == "facial"


def test_versions_are_shared_out_evenly(db, visited):
    key = "facial|6-9m|t1"
    texts = ["Hi {first_name}, the team at {clinic_name} would be happy to welcome you back for a visit.",
             "Hi {first_name}, is it time for a little moment for you at {clinic_name}? Reply to plan it.", FACIAL]
    ts = [add(db, 2, key, body) for body in texts]
    assert [t.variant for t in ts] == ["A", "B", "C"]
    used = [card(db, visited((200, "Facial"))).template_id for _ in range(9)]
    assert sorted(used.count(t.id) for t in ts) == [3, 3, 3]


def test_the_same_patient_does_not_get_the_same_template_within_18_months(db, visited):
    p = visited((200, "Facial"), email_opt_in=False)  # else the card moves to an email
    first = card(db, p)
    first.status, first.sent_at = "done", NOW
    second = card(db, p, kind="reactivation")
    assert second.template_id is None and second.block_reason == "no_template"  # only one fits this clinic, and it was used
    second.status = "withdrawn"
    first.sent_at = NOW - timedelta(days=pool.NO_REPEAT_DAYS + 1)
    third = card(db, p, kind="reactivation")
    assert third.template_id == first.template_id


def test_a_cycle_message_may_come_back_every_cycle(db, visited):
    p = visited((25, "Facial"))
    first = card(db, p, kind="nurture_reminder", meta={"service": "Facial"})
    first.status, first.sent_at = "done", NOW
    assert card(db, p, kind="nurture_reminder", meta={"service": "Facial"}).template_id == first.template_id


def test_a_template_of_another_clinic_is_never_used(db, tenant, visited):
    from app.modules.tenancy import create_tenant_with_owner

    other = create_tenant_with_owner(db, "Other", "", f"{uuid.uuid4().hex[:6]}@example.com", "O")
    t = add(db, 4, "skin", FACIAL)
    p = visited((200, "Facial"))
    t.tenant_id = other.id
    a = card(db, p)
    assert a.template_id != t.id
    a.status = "withdrawn"
    t.tenant_id = tenant.id
    assert card(db, p).template_id == t.id


def test_values_go_in_once_and_a_strange_name_stays_plain_text(db, make_patient):
    a = card(db, make_patient(first_name="{booking_link}"))
    assert "{booking_link}" in a.draft_body
    actions.approve(db, a.tenant_id, a.id, "s@x.com", body=a.draft_body.replace("{booking_link}", "Ana"))
    assert a.status == "approved"


def test_the_clinic_greeting_and_sign_off_are_used(db, tenant, visited):
    brand.save_voice(db, tenant.id, brand.BrandVoice(greeting="Dear", sign_off="Warmly,\nThe team"), "o@x.com")
    a = card(db, visited((200, "Facial")), channel="email")
    assert a.draft_body.startswith("Dear Ana,") and a.draft_body.endswith("Warmly,\nThe team") and a.draft_subject


# ---------- an empty pool ----------

def test_with_no_template_nothing_can_be_sent_but_staff_may_write(db, tenant, visited):
    only(db)
    a = card(db, visited((200, "Facial")))
    assert a.status == "awaiting_approval" and a.draft_body is None and a.block_reason == "no_template"
    assert a.drafts["call"]["script"]  # a call is always possible
    with pytest.raises(actions.ActionError, match="No approved message"):
        actions.approve(db, tenant.id, a.id, "s@x.com")
    actions.approve(db, tenant.id, a.id, "s@x.com", body="Hi Ana, it is Sam from the clinic. Fancy a visit?")
    assert outreach.send_action(db, a.id, NOW) == "sent"


def test_an_approval_writes_the_waiting_cards_again(db, visited):
    only(db)
    a = card(db, visited((200, "Facial")))
    edited = card(db, visited((200, "Facial")))
    edited.edited = True
    german = add(db, 5, "universal", "Bonjour {first_name}, nous serions ravis de vous revoir chez {clinic_name} pour une visite.",
                 language="fr", approve=False)
    assert pool.approve(db, db.info["clinic"], german.id, "a@x.com") == []  # another language helps nobody here
    t = add(db, 4, "skin", FACIAL, approve=False)
    assert pool.approve(db, db.info["clinic"], t.id, "a@x.com") == [a.id] and a.status == "pending_ai"
    assert templates.write_action(db, a.id, NOW) == "ok" and a.template_id == t.id


def test_another_version_rotates_and_says_when_there_is_none(db, visited):
    x = add(db, 4, "skin", FACIAL)
    y = add(db, 4, "skin", "Hi {first_name}, the team at {clinic_name} would be happy to welcome you back for a visit.")
    only(db, x, y)
    a = card(db, visited((200, "Facial")))
    first = a.template_id
    assert templates.another_version(db, a, NOW) == "ok" and a.template_id != first and a.template_id in (x.id, y.id)
    only(db, x)
    a.status = "pending_ai"
    templates.write_action(db, a.id, NOW)
    assert templates.another_version(db, a, NOW) == "no_other" and a.template_id == x.id


# ---------- versions ----------

def test_new_wording_is_a_new_version_and_the_old_one_works_until_approval(db, visited):
    t = add(db, 4, "skin", FACIAL)
    a = card(db, visited((200, "Facial")))
    old_body = t.body
    v2 = pool.edit(db, db.info["clinic"], t.id, subject=None, body="Hi {first_name}, {clinic_name} would be glad to see you for a visit. Shall we find a day?", by="b@x.com")
    assert (v2.family_id, v2.version, v2.status) == (t.family_id, 2, "in_review")
    assert t.status == "approved" and t.body == old_body
    assert pool.approve(db, db.info["clinic"], v2.id, "b@x.com") == [a.id]  # the unsent card gets the new wording
    assert t.status == "retired" and v2.status == "approved"
    templates.write_action(db, a.id, NOW)
    assert a.template_id == v2.id


def test_rejected_and_retired_templates_cannot_be_approved(db):
    t = add(db, 4, "skin", FACIAL, approve=False)
    with pytest.raises(templates.TemplateError, match="Say why"):
        pool.reject(db, db.info["clinic"], t.id, " ", "a@x.com")
    pool.reject(db, db.info["clinic"], t.id, "Too stiff", "a@x.com")
    for fn in (pool.approve, lambda d, c, i, b: pool.edit(d, c, i, subject=None, body=FACIAL + " Thank you", by=b)):
        with pytest.raises(templates.TemplateError):
            fn(db, db.info["clinic"], t.id, "a@x.com")


# ---------- the last check ----------

def test_a_template_retired_after_approval_is_not_sent_and_the_card_comes_back(db, tenant, visited):
    t = add(db, 4, "skin", FACIAL)
    a = card(db, visited((200, "Facial")))
    actions.approve(db, tenant.id, a.id, "s@x.com")
    pool.retire(db, db.info["clinic"], t.id)
    assert outreach.send_action(db, a.id, NOW) == "picked_again"
    assert a.status == "awaiting_approval" and a.template_id not in (None, t.id) and a.approved_at is None
    assert db.scalar(select(outreach.Message).where(outreach.Message.action_id == a.id)) is None
    actions.approve(db, tenant.id, a.id, "s@x.com")
    assert outreach.send_action(db, a.id, NOW) == "sent"


def test_a_message_written_before_templates_existed_is_not_sent(db, tenant, make_patient):
    a = actions.create_action(db, make_patient(), "outreach", channel="sms")
    actions.apply_draft(db, a, action_text="x", body="Hi Ana, AI text", subject=None, call_script=None, sentiment=None, channel=None,
                        model="gemini", fallback=False, drafts={"sms": {"body": "Hi Ana, AI text"}})
    with pytest.raises(actions.ActionError):
        actions.approve(db, tenant.id, a.id, "s@x.com")
    a.status = "approved"  # approved the day before this version was deployed
    assert outreach.send_action(db, a.id, NOW) == "blocked:no_approved_template"
    a.status = "awaiting_approval"
    assert templates.reopen_waiting(db, tenant.id) == [a.id]  # the morning run gives it a template


@pytest.mark.parametrize("body, why", [
    ("Hi Ana, your BOTOX is due", "medicine"), ("Hi Ana, du Vistabel pour vous", "medicine"), ("Hi {first_name}, see you soon", "curly")])
def test_staff_cannot_send_a_medicine_name_or_an_empty_slot(db, tenant, visited, body, why):
    a = card(db, visited((200, "Facial")))
    with pytest.raises(actions.ActionError, match=why):
        actions.approve(db, tenant.id, a.id, "s@x.com", body=body)


def test_a_clinic_with_a_medicine_in_its_name_can_still_send(db, tenant, visited):
    tenant.name = "Botox & Beauty"
    a = card(db, visited((200, "Facial")))
    actions.approve(db, tenant.id, a.id, "s@x.com")
    assert outreach.send_action(db, a.id, NOW) == "sent"


def test_a_booking_made_after_approval_stops_the_message(db, tenant, visited):
    p = visited((200, "Facial"))
    a = card(db, p, kind="reactivation")
    actions.approve(db, tenant.id, a.id, "s@x.com")
    p.next_appt_at = NOW + timedelta(days=3)
    assert outreach.send_action(db, a.id, NOW) == "blocked:already_booked"


def test_an_opt_out_after_approval_stops_the_message(db, tenant, visited):
    p = visited((200, "Facial"))
    a = card(db, p, kind="reactivation")
    actions.approve(db, tenant.id, a.id, "s@x.com")
    patients.mark_sms_opted_out(db, p.id)
    db.refresh(p)
    assert outreach.send_action(db, a.id, NOW) == "blocked:no_sms_consent"


# ---------- do not contact ----------

def test_a_flagged_patient_is_not_contacted(db, tenant, visited):
    p = visited((200, "Facial"), (240, "Facial"), (280, "Facial"))
    a = card(db, p, kind="reactivation")
    actions.approve(db, tenant.id, a.id, "s@x.com")
    patients.suppress(db, p, "clinic_flag", "o@x.com")
    assert outreach.send_action(db, a.id, NOW) == "blocked:do_not_contact"
    rules.run_rules(db, tenant, NOW)
    assert db.scalar(select(actions.Action).where(actions.Action.patient_id == p.id, actions.Action.kind == "outreach")) is None
    assert outreach.check_eligibility(db, tenant, p, "sms", NOW, conversational=True) is None  # answering them is fine
    patients.suppress(db, p, "erasure", "o@x.com")
    assert outreach.check_eligibility(db, tenant, p, "sms", NOW, conversational=True) == "do_not_contact"
    assert patients.lift_suppression(db, p) == 1 and patients.suppression(db, p.id) == "erasure"  # erasure cannot be lifted


def test_a_flag_can_have_an_end(db, visited):
    p = visited((200, "Facial"))
    patients.suppress(db, p, "clinic_flag", "o@x.com", until=NOW + timedelta(days=30))
    assert patients.suppression(db, p.id, NOW) == "clinic_flag" and patients.suppression(db, p.id, NOW + timedelta(days=31)) is None


def test_nurture_skips_a_flagged_patient(db, tenant, visited):
    p, q = visited((1, "Facial")), visited((1, "Facial"))
    nurture.sync_from_visits(db, tenant, filename="", stats={}, consent=True, user_email="")
    patients.suppress(db, p, "clinic_flag", "o@x.com")
    made = {actions.get_action(db, i).patient_id for i in nurture.run_nurture(db, tenant, now=NOW)}
    assert p.id not in made and q.id in made


# ---------- drafts from the AI ----------

def test_ai_drafts_are_checked_and_wait_for_review(db, monkeypatch):
    seen = []

    def fake(spec):
        assert type(spec) is TemplateSpec
        seen.append(spec)
        return [TemplateDraft(subject="", body=FACIAL), TemplateDraft(subject="", body="Hi {first_name}, Botox time at {clinic_name} for you!"),
                TemplateDraft(subject="", body="Hi {first_name}, {injector_name} at {clinic_name} would be glad to see you.")]

    monkeypatch.setattr(pool.ai_agent, "ai_on", lambda *, patient_data: True)
    monkeypatch.setattr(pool.ai_agent, "draft_templates", fake)
    job = ask_ai(db, purpose="reactivation", channel="sms", language="en", level=2, key="facial|6-9m|t2", by="a@x.com")
    assert seen[0].treatment == "facial" and seen[0].count == 3
    assert job.kept == 1 and [d["reasons"][0][:20] for d in job.dropped] == ["Names a prescription", "Uses a detail these "]
    made = db.scalars(select(MessageTemplate).where(MessageTemplate.job_id == job.id)).all()
    assert [(t.status, t.source) for t in made] == [("in_review", "ai")]  # never used before a person approves it


def test_generation_stops_when_a_segment_has_enough_or_the_ai_is_off(db):
    with pytest.raises(templates.TemplateError, match="AI is off"):
        ask_ai(db, purpose="reactivation", channel="sms", language="en", level=4, key="skin", by="a@x.com")
    add(db, 4, "skin", FACIAL)
    with pytest.raises(templates.TemplateError, match="enough"):
        ask_ai(db, purpose="reactivation", channel="sms", language="en", level=4, key="skin", by="a@x.com")


def test_the_ai_can_be_asked_for_more_versions_up_to_a_limit(db, monkeypatch):
    seen = []
    monkeypatch.setattr(pool.ai_agent, "ai_on", lambda *, patient_data: True)
    monkeypatch.setattr(pool.ai_agent, "draft_templates", lambda spec: seen.append(spec) or [])
    ask = {"purpose": "reactivation", "channel": "sms", "language": "en", "level": 4, "key": "skin", "by": "a@x.com"}
    add(db, 4, "skin", FACIAL)
    ask_ai(db, **ask, count=2)
    monkeypatch.setattr(pool, "MAX_VERSIONS", 2)
    ask_ai(db, **ask, count=3)
    assert [s.count for s in seen] == [2, 1]
    monkeypatch.setattr(pool, "MAX_VERSIONS", 1)
    with pytest.raises(templates.TemplateError, match="enough"):
        ask_ai(db, **ask, count=1)


def test_the_ai_request_is_shown_first_then_sent_once_and_every_draft_comes_back(client, db, monkeypatch):
    seen = []

    def fake(spec):
        seen.append(spec)
        return [TemplateDraft(subject="", body=FACIAL), TemplateDraft(subject="", body="Hi {first_name}, Botox time at {clinic_name} for you!")]

    monkeypatch.setattr(pool.ai_agent, "ai_on", lambda *, patient_data: True)
    monkeypatch.setattr(pool.ai_agent, "draft_templates", fake)
    root = at(db) + "/criteria"
    cid = client.post(root, json={"purpose": "reactivation", "category": "skin", "name": "Our private name"}).json()["id"]
    ready = client.post(f"{root}/{cid}/generate", json={"channel": "sms", "count": 2}).json()
    assert ready["status"] == "ready" and seen == []  # shown, not sent yet
    assert client.get(f"{root}/{cid}").json()["jobs"] == []
    done = client.post(f"{at(db)}/jobs/{ready['id']}/run").json()
    assert seen[0].model_dump(mode="json") == ready["prompt"] and "Our private name" not in str(ready["prompt"])
    assert done["status"] == "done" and [d["body"] for d in done["kept_drafts"]] == [FACIAL] and len(done["dropped"]) == 1
    assert client.post(f"{at(db)}/jobs/{ready['id']}/run").status_code == 409 and len(seen) == 1
    assert client.post(f"{at(db)}/jobs/{uuid.uuid4()}/run").status_code == 404
    page = client.get(f"{root}/{cid}").json()
    assert page["ai_rules"] and page["jobs"][0]["kept_drafts"] == done["kept_drafts"]


def test_a_failed_ai_request_says_so(db, monkeypatch):
    def down(spec):
        raise RuntimeError("no answer")

    monkeypatch.setattr(pool.ai_agent, "ai_on", lambda *, patient_data: True)
    monkeypatch.setattr(pool.ai_agent, "draft_templates", down)
    job = ask_ai(db, purpose="reactivation", channel="sms", language="en", level=4, key="skin", by="a@x.com")
    assert job.status == "failed" and job.kept == 0


def test_a_card_says_how_its_message_was_made(client, db, visited):
    only(db)
    add(db, 4, "skin", FACIAL)
    p = visited((200, "Facial"))
    a = card(db, p)

    def shown():
        cards = client.get("/api/today").json()["cards"]
        return next(c for c in cards if c["id"] == str(a.id))["previews"][0]["made"]

    made = shown()
    assert made["approved_by"] == "clinic"  # an owner did, before templates moved to admin
    assert made["segment_key"] == "skin" and made["source"] == "clinic" and made["details"]["first_name"] == p.first_name
    a.draft_body, a.edited = "Hello, our own words.", True
    db.flush()
    assert shown() == {"edited": True}


# ---------- criteria ----------

def test_criteria_with_only_some_conditions_match_and_the_most_specific_wins(db, visited):
    only(db)
    p = visited((200, "Facial"))  # a facial, 6 to 9 months ago, one visit
    text = "Hi {first_name}, %s from {clinic_name}. Shall we plan your next visit together?"
    wide = add(db, *segments.segment(tier="t1"), text % "a warm hello after your first visit")
    a = card(db, p)
    assert a.template_id == wide.id
    for choices, words in (({"window": "6-9m"}, "it has been a little while, a note"), ({"category": "skin", "tier": "t1"}, "your skin came to mind, greetings"),
                           ({"treatment": "facial"}, "thinking of facials today, regards")):
        better = add(db, *segments.segment(**choices), text % words)
        assert a.status == "pending_ai"  # a waiting card gets the better message as soon as it is approved
        templates.write_action(db, a.id, NOW)
        assert a.template_id == better.id
    for other in ({"treatment": "peel"}, {"window": "12m+"}, {"tier": "t3"}, {"category": "laser"}):
        add(db, *segments.segment(**other), text % f"sent for {sorted(other.items())[0][0]} {'x' * len(str(other))}")
        assert a.status == "awaiting_approval"  # not for this patient: the card is left alone


def test_a_better_message_does_not_replace_what_staff_wrote(db, visited):
    only(db)
    add(db, 5, "universal", "Hi {first_name}, a short hello from {clinic_name}. Shall we plan a visit?")
    a = card(db, visited((200, "Facial")))
    a.edited = True
    add(db, 4, "skin", FACIAL)
    assert a.status == "awaiting_approval" and "a short hello" in a.draft_body


def test_criteria_are_created_once_and_archived_with_their_messages(db, visited):
    only(db)
    p = visited((200, "Facial"))
    c = pool.create_criteria(db, db.info["clinic"], purpose="reactivation", name="  Facial   fans ", by="a@x.com", treatment="facial")
    assert (c.name, c.level, c.segment_key) == ("Facial fans", 2, "facial|any|any")
    with pytest.raises(templates.TemplateError, match="exist already"):
        pool.create_criteria(db, db.info["clinic"], purpose="reactivation", name="", by="a@x.com", treatment="facial")
    t = add(db, c.level, c.segment_key, FACIAL)
    waiting = pool.create(db, db.info["clinic"], purpose="reactivation", channel="sms", language="en", level=2, key=c.segment_key, subject=None,
                          body="Hi {first_name}, {clinic_name} here with a completely different idea for you. When could you come?", by="a@x.com")
    a = card(db, p)
    assert a.template_id == t.id
    assert pool.archive_criteria(db, db.info["clinic"], c.id) == [a.id] and {t.status, waiting.status} == {"retired"}
    with pytest.raises(LookupError):
        pool.get_criteria(db, db.info["clinic"], c.id)
    again = pool.create_criteria(db, db.info["clinic"], purpose="reactivation", name="New", by="a@x.com", treatment="facial")
    assert again.id == c.id and again.archived_at is None and pool.find_criteria(db, db.info["clinic"], "reactivation", "facial|any|any").name == "New"


def test_every_message_has_criteria_and_the_fallback_cannot_be_archived(db):
    add(db, 4, "skin", FACIAL)
    assert pool.find_criteria(db, db.info["clinic"], "reactivation", "skin") is not None
    everyone = pool.find_criteria(db, db.info["clinic"], "reactivation", "universal") or pool.create_criteria(db, db.info["clinic"], purpose="reactivation", name="", by="a@x.com")
    with pytest.raises(templates.TemplateError, match="falls back"):
        pool.archive_criteria(db, db.info["clinic"], everyone.id)


def test_criteria_that_make_no_sense_are_refused():
    with pytest.raises(templates.TemplateError, match="do not write"):
        pool.check_criteria(purpose="reactivation", treatment="weight_loss")
    with pytest.raises(templates.TemplateError, match="win-back"):
        pool.check_criteria(purpose="thanks", lapse_window="6-9m")


def test_patients_are_counted_and_large_groups_are_proposed(db, tenant, visited):
    for _ in range(pool.OWN_TEMPLATES_FROM):
        visited((200, "Facial"))
    visited((400, "Massage"))
    visited((5, "Facial"))  # not dormant: no win-back
    people = pool.patient_traits(db, tenant, NOW)
    assert pool.patients_in(people, "reactivation", 2, "facial|any|any") == 10
    assert pool.patients_in(people, "thanks", 2, "facial|any|any") == 11
    assert pool.patients_in(people, "reactivation", 2, "peel|any|any") == 0
    keys = [x["segment_key"] for x in pool.proposals(people, {"universal"}, limit=20)]
    assert "skin" in keys and "facial|6-9m|t1" in keys and f"s:{segments.own_id('Facial')}|any|any" in keys
    assert not any("massage" in k or "wellness" in k or "injector" in k for k in keys)
    assert "skin" not in [x["segment_key"] for x in pool.proposals(people, {"universal", "skin"}, limit=20)]


# ---------- criteria from the clinic's own records ----------

def _visit(db, tenant, p, days, service, *, category=None, provider="Shauna", status="closed", price=100, hour=19):
    patients.upsert_appointment(db, tenant.id, "test", uuid.uuid4().hex[:10], patient_id=p.id, service_name=service, service_category=category,
                                provider_name=provider, start_at=NOW.replace(hour=hour) - timedelta(days=days), status=status, price=price)
    patients.recompute_stats(db, tenant.id, NOW)
    db.refresh(p)


def test_the_choices_are_the_clinics_own_services_and_staff(client, db, tenant, make_patient):
    p = make_patient()
    _visit(db, tenant, p, 200, "Soin  Glass Skin", category="Soins Coréens")
    _visit(db, tenant, p, 210, "soin glass skin", category="Soins Coréens", provider="AMINA")
    _visit(db, tenant, p, 220, "Option masque", category="Soins Coréens")  # an add-on
    _visit(db, tenant, p, 230, "Ozempic", category="Minceur")  # never the subject of outreach
    patients.upsert_service(db, tenant.id, "test", "s9", name="Peeling doux", category="Peelings")  # on the price list, nobody had it yet
    page = client.get(at(db)).json()
    assert sorted(s["name"].lower() for s in page["services"]) == ["peeling doux", "soin glass skin"]
    assert {g["name"] for g in page["groups"]} == {"Soins Coréens", "Peelings"} and {s["name"] for s in page["staff"]} == {"Shauna", "AMINA"}
    assert {x["code"] for x in page["treatments"]} == {"peel", "facial"} or {x["code"] for x in page["treatments"]} == {"peel"}
    assert page["genders_known"] is False
    p.gender = "f"
    db.flush()
    assert client.get(at(db)).json()["genders_known"] is True


@pytest.mark.parametrize("choice, change", [
    ({"service": segments.own_id("Glow facial")}, {"service": "Other facial"}), ({"group": segments.own_id("Face care")}, {"category": "Peels"}),
    ({"staff": segments.own_id("Shauna")}, {"provider": "Amina"}), ({"spend": 150}, {"price": 149}), ({"when": "weekday"}, {"hour": 1}),
    ({"gender": "f"}, {"gender": "m"}), ({"gender": "f"}, {"gender": None}), ({"missed": True}, {"missed": False})])
def test_each_condition_lets_the_right_patients_in(db, tenant, make_patient, choice, change):
    only(db)
    fallback = add(db, 5, "universal", "Hi {first_name}, a short hello from {clinic_name}. Shall we plan a visit?")
    special = add(db, *segments.segment(**choice), FACIAL)

    def picked(**kw):
        p = make_patient()
        p.gender = kw.pop("gender", "f")
        missed = kw.pop("missed", True)
        _visit(db, tenant, p, 204, **{"service": "Glow facial", "category": "Face care", "price": 150, **kw})  # a Friday at noon
        if missed:
            _visit(db, tenant, p, 100, "Glow facial", status="no_show")
        level, key = segments.segment(**choice)
        n = pool.patients_in(pool.patient_traits(db, tenant, NOW), "reactivation", level, key)
        return card(db, p).template_id, n

    assert picked() == (special.id, 1)
    assert picked(**change) == (fallback.id, 1)  # and the count agrees with what is sent


def test_the_clinics_own_service_wins_over_our_general_kind(db, tenant, make_patient):
    only(db)
    p = make_patient()
    _visit(db, tenant, p, 200, "Glow facial (50min) -", category="Face care")
    text = "Hi {first_name}, %s from {clinic_name}. Shall we plan your next visit together?"
    general = add(db, *segments.segment(treatment="facial", window="6-9m", tier="t1"), text % "a warm hello about your skin")
    a = card(db, p)
    assert a.template_id == general.id
    own = add(db, *segments.segment(service=segments.own_id("Glow facial (50min) -")), text % "it is time for your {service_name}, a note")
    assert a.status == "pending_ai"
    templates.write_action(db, a.id, NOW)
    assert a.template_id == own.id and "your Glow facial, a note" in a.draft_body
    assert a.drafts["sms"]["made"]["names"] == {segments.own_id("Glow facial (50min) -"): "Glow facial (50min) -"}


def test_a_sensitive_or_unknown_service_name_is_never_put_in_a_message(db, tenant, make_patient):
    only(db)
    add(db, 5, "universal", "Hi {first_name}, it is time for your {service_name} at {clinic_name}. When could you come?")
    for service in ("Botox front", "Forfait Marie"):
        p = make_patient()
        _visit(db, tenant, p, 200, service)
        assert card(db, p).block_reason == "no_template"
    assert segments.service_name("Visage et cou (séance) - (20min)", "facial") == "Visage et cou"


def test_criteria_need_something_from_the_clinics_own_records(client, db, tenant, make_patient):
    _visit(db, tenant, make_patient(), 200, "Glow facial", category="Face care")
    root, base = at(db) + "/criteria", {"purpose": "reactivation"}
    ok = {**base, "service": segments.own_id("Glow facial"), "staff": segments.own_id("Shauna"), "spend": 50, "when": "weekday"}
    assert client.post(f"{root}/preview", json=ok).json()["patients"] == 1
    cid = client.post(root, json=ok).json()["id"]
    page = client.get(f"{root}/{cid}").json()
    assert page["names"][ok["service"]] == "Glow facial" and page["example"]["injector_name"] == "Shauna" and page["example"]["service_name"] == "Glow facial"
    assert client.post(root, json={**base, "service": segments.own_id("Someone else's service")}).status_code == 409
    assert client.post(root, json={**base, "service": ok["service"], "treatment": "facial"}).status_code == 409
    for bad in ({"service": "Glow facial"}, {"staff": "Shauna"}, {"gender": "Femme"}, {"spend": 0}, {"when": "at 5"}):
        assert client.post(root, json={**base, **bad}).status_code == 422, bad
    from app.modules.audit.models import AuditEvent
    assert "Glow facial" in db.scalars(select(AuditEvent.summary).where(AuditEvent.event_type == "message_template")).all()[-1]


# ---------- the API ----------

@pytest.fixture
def client(db, tenant):
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    principal = Principal(owner.id, tenant.id, "owner", owner.email)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: principal
    c = TestClient(app)
    c.cookies.set(ADMIN_COOKIE_NAME, create_admin_token(db, "admin@example.com"))
    return c


@pytest.fixture
def queued(monkeypatch):
    out = []
    monkeypatch.setattr(actions.service, "enqueue", lambda q, path, payload, task_id=None, run_at=None: out.append((payload, task_id)))
    return out


def test_only_a_platform_admin_reaches_the_messages(client, db):
    t = pool.list_criteria(db, db.info["clinic"])[0]
    any_id = uuid.uuid4()
    gets = ("", f"/criteria/{t.id}")
    posts = ("/starters", "/criteria", "/criteria/preview", f"/criteria/{t.id}/rename", f"/criteria/{t.id}/archive", f"/criteria/{t.id}/messages",
             f"/criteria/{t.id}/generate", f"/jobs/{any_id}/run", f"/{any_id}/approve", f"/{any_id}/reject", f"/{any_id}/edit", f"/{any_id}/retire")
    assert all(client.get(at(db) + path).status_code == 200 for path in gets)
    assert client.get(f"/api/admin/clinics/{any_id}/templates").status_code == 404  # no such clinic
    client.cookies.clear()  # the clinic's owner is still signed in to the clinic app
    assert client.get("/api/today").status_code == 200 and client.get("/api/templates").status_code == 404
    assert {client.get(at(db) + path).status_code for path in gets} == {401} == {client.post(at(db) + path).status_code for path in posts}


def test_a_clinic_never_sees_or_changes_the_messages_of_another(client, db, tenant, visited, monkeypatch):
    from app.modules.tenancy import create_tenant_with_owner

    other = create_tenant_with_owner(db, "Other", "", f"{uuid.uuid4().hex[:6]}@example.com", "O")
    choices = {"purpose": "reactivation", "category": "skin"}
    theirs = pool.create_criteria(db, other.id, name="Theirs", by="o@x.com", **choices)
    t = pool.create(db, other.id, purpose="reactivation", channel="sms", language="en", level=4, key="skin", subject=None, body=FACIAL, by="o@x.com")
    monkeypatch.setattr(pool.ai_agent, "ai_on", lambda *, patient_data: True)
    job = pool.prepare_job(db, other.id, purpose="reactivation", channel="sms", language="en", level=4, key="skin", by="o@x.com", count=1)
    first = client.get(at(db))
    assert "Theirs" not in first.text and str(t.id) not in first.text and str(theirs.id) not in first.text
    text = {"channel": "sms", "body": FACIAL}
    assert client.get(f"{at(db)}/criteria/{theirs.id}").status_code == 404
    for path, body in ((f"/criteria/{theirs.id}/rename", {"name": "x"}), (f"/criteria/{theirs.id}/archive", None), (f"/criteria/{theirs.id}/messages", text),
                       (f"/criteria/{theirs.id}/generate", {"channel": "sms"}), (f"/jobs/{job.id}/run", None), (f"/{t.id}/approve", None),
                       (f"/{t.id}/reject", {"reason": "x"}), (f"/{t.id}/edit", {"body": FACIAL + " Yes?"}), (f"/{t.id}/retire", None)):
        assert client.post(f"{at(db)}{path}", json=body).status_code == 404, path
    assert t.status == "in_review" and theirs.name == "Theirs" and theirs.archived_at is None and job.status == "ready"
    # The same criteria and the same words are free for this clinic, and an approval next door leaves its cards alone.
    assert client.post(at(db) + "/criteria/preview", json=choices).json()["exists"] is None
    a = card(db, visited((200, "Facial")))
    before = a.template_id
    assert pool.approve(db, other.id, t.id, "o@x.com") == [] and a.status == "awaiting_approval" and a.template_id == before
    assert add(db, 4, "skin", FACIAL).tenant_id == tenant.id


def test_a_new_clinic_starts_with_the_starters_in_its_own_language(client, db, tenant):
    for x in db.scalars(select(MessageTemplate).where(MessageTemplate.tenant_id == tenant.id)):
        db.delete(x)
    merge_settings(db, tenant, {"language": "fr"})
    db.flush()
    n = sum(s["language"] == "fr" for s in STARTERS)
    assert client.post(at(db) + "/starters").json() == {"added": n} and client.post(at(db) + "/starters").json() == {"added": 0}
    page = client.get(at(db)).json()
    assert page["language"] == "fr" and len(page["in_review"]) == n and {m["language"] for m in page["in_review"]} == {"fr"}


def test_the_ai_is_asked_a_limited_number_of_times_a_day(db, monkeypatch):
    monkeypatch.setattr(pool.ai_agent, "ai_on", lambda *, patient_data: True)
    monkeypatch.setattr(pool.ai_agent, "draft_templates", lambda spec: [])
    monkeypatch.setattr(pool, "AI_REQUESTS_A_DAY", 1)
    ask = {"purpose": "reactivation", "channel": "sms", "language": "en", "level": 4, "key": "skin", "by": "a@x.com"}
    ask_ai(db, **ask)
    with pytest.raises(templates.TemplateError, match="tomorrow"):
        ask_ai(db, **ask)


def test_review_flow_over_the_api(client, db, visited, queued):
    only(db)
    a = card(db, visited((200, "Facial")))
    root, choices = at(db) + "/criteria", {"purpose": "reactivation", "category": "skin"}
    seen = client.post(f"{root}/preview", json=choices).json()
    assert seen["patients"] == 1 and seen["exists"] is None
    cid = client.post(root, json={**choices, "name": "Skin"}).json()["id"]
    assert client.post(f"{root}/preview", json=choices).json()["exists"] == cid
    assert client.post(root, json=choices).status_code == 409 and client.post(root, json={**choices, "patient": "Ana"}).status_code == 422
    base = {"channel": "sms"}
    assert client.post(f"{root}/{cid}/messages", json={**base, "body": "Hi {first_name}, Botox at {clinic_name}!"}).status_code == 409
    assert client.post(f"{root}/{cid}/generate", json=base).json()["detail"].startswith("The AI is off")
    t = client.post(f"{root}/{cid}/messages", json={**base, "body": FACIAL}).json()
    assert t["status"] == "in_review" and t["required_slots"] == ["first_name", "clinic_name", "treatment_name"]
    first = client.get(at(db)).json()
    assert [(x["id"], x["criteria_id"]) for x in first["in_review"]] == [(t["id"], cid)]
    mine = next(c for c in first["criteria"] if c["id"] == cid)
    assert mine["messages"] == [{**base, "approved": 0, "in_review": 1}] and first["waiting_cards"] == 1
    assert not {"other", "weight_loss"} & {x["code"] for x in first["treatments"]}
    r = client.post(f"{at(db)}/{t['id']}/approve").json()
    assert r["cards_written_again"] == 1
    payload, name = queued[-1]
    assert payload == {"action_id": str(a.id)} and name != f"ai-{a.id}"  # Cloud Tasks refuses a name it has seen
    assert client.post(f"{at(db)}/{t['id']}/approve").status_code == 409
    assert client.post(f"{at(db)}/{uuid.uuid4()}/approve").status_code == 404
    one = client.get(f"{root}/{cid}").json()
    assert [m["status"] for m in one["messages"]] == ["approved"] and one["ai_on"] is False and one["fallback"] is False
    assert client.post(f"{root}/{cid}/rename", json={"name": "Skin care"}).json() == {"name": "Skin care"}
    assert client.post(f"{root}/{cid}/archive").json() == {"ok": True, "cards_written_again": 0}  # the card is being written already
    assert client.get(f"{root}/{cid}").status_code == 404


# ---------- feedback from the clinic's people ----------

def test_what_staff_do_with_a_message_reaches_the_admin_without_the_patients_details(client, db, tenant, visited, queued):
    t = add(db, 4, "skin", "Hi {first_name}, your skin may enjoy another {treatment_name} at {clinic_name}. {injector_name} is happy to see you.")
    only(db, t)
    cards = [card(db, visited((200, "Facial"), first_name=n, last_name="Zimmerdale")) for n in ("Zephyrine", "Ottoline", "Isolde")]
    assert client.post(f"/api/actions/{cards[0].id}/approve").status_code == 200
    text = f"Hello OTTOLINE Zimmerdale! Dr Moreau at {tenant.name} has a facial for you. Call +1 (602) 555-0142 or a.b@c.com, 2 slots left."
    assert client.post(f"/api/actions/{cards[1].id}/approve", json={"body": text, "why": "tone", "share": True}).status_code == 200
    assert client.post(f"/api/actions/{cards[2].id}/approve", json={"body": "Hi Isolde, how is your knee?", "why": "personal", "share": True}).status_code == 200
    page = client.get(at(db)).json()
    personal, changed = page["changes"]
    assert changed["reason"] == "tone" and changed["template"]["id"] == str(t.id) and changed["criteria_id"]
    assert changed["body"] == ("Hello {first_name} […]! {injector_name} at {clinic_name} has a {treatment_name} for you. Call […] or […], 2 slots left.")
    assert personal["reason"] == "personal" and personal["body"] is None  # about one patient: the wording is not kept
    assert "knee" not in str(page) and "Ottoline" not in str(page) and "Zimmerdale" not in str(page)
    one = client.get(f"{at(db)}/criteria/{changed['criteria_id']}").json()
    assert next(m for m in one["messages"] if m["id"] == str(t.id))["feedback"] == {"used": 1, "edited": 2} and len(one["changes"]) == 2
    assert client.post(f"/api/actions/{cards[0].id}/approve", json={"why": "because"}).status_code == 422
    # The admin makes a good change the next version. It waits for approval like any other.
    new = client.post(f"{at(db)}/{t.id}/edit", json={"body": "Hello {first_name}! {injector_name} at {clinic_name} has a {treatment_name} for you."}).json()
    assert new["status"] == "in_review" and new["version"] == 2 and t.status == "approved"
    assert client.post(f"{at(db)}/{t.id}/edit", json={"body": changed["body"]}).status_code == 409  # a hidden detail is not wording


def feedback(db, a):
    f = actions.MessageFeedback
    return tuple(db.execute(select(f.decision, f.reason, f.body).where(f.action_id == a.id)).one())


def test_a_changed_text_is_kept_only_when_staff_share_it(client, db, visited, queued):
    only(db, add(db, 4, "skin", FACIAL))
    a = card(db, visited((200, "Facial"), first_name="Anna", last_name="Bell"))
    text = "Hi Anna, born 3 May 1988. How is the pregnancy, and is Tom well?"
    assert client.post(f"/api/actions/{a.id}/approve", json={"body": text, "why": "tone"}).status_code == 200
    assert feedback(db, a) == ("edited", "tone", None)
    page = client.get(at(db)).json()
    assert page["changes"][0]["reason"] == "tone" and page["changes"][0]["body"] is None and "pregnancy" not in str(page)


@pytest.mark.parametrize("again", [{}, {"why": "tone", "share": True}, {"body": "Hi Zephyrine, and how is your knee now?", "share": True}])
def test_a_personal_text_stays_out_when_the_card_is_approved_again(client, db, visited, queued, again):
    only(db, add(db, 4, "skin", FACIAL))
    a = card(db, visited((200, "Facial"), first_name="Zephyrine"))
    client.post(f"/api/actions/{a.id}/approve", json={"body": "Hi Zephyrine, how is your knee after surgery?", "why": "personal"})
    actions.mark_failed(db, a, "provider error")
    assert a.status == "awaiting_approval" and a.edited  # back on Today with the text staff wrote
    assert client.post(f"/api/actions/{a.id}/approve", json=again).status_code == 200
    assert feedback(db, a) == ("edited", "personal", None)
    assert "knee" not in str(client.get(at(db)).json())


def test_a_personal_text_stays_out_after_another_message_was_on_the_card(client, db, visited, queued):
    only(db, add(db, 4, "skin", FACIAL),
         add(db, 4, "skin", "Hi {first_name}, we would love to see you again at {clinic_name}. When could you come by?"))
    a = card(db, visited((200, "Facial"), first_name="Zephyrine"))
    first = a.template_id
    client.post(f"/api/actions/{a.id}/approve", json={"body": "Hi Zephyrine, how is your knee after surgery?", "why": "personal"})
    actions.mark_failed(db, a, "provider error")
    client.post(f"/api/actions/{a.id}/rewrite")
    client.post(f"/api/actions/{a.id}/rewrite")
    assert a.template_id == first
    client.post(f"/api/actions/{a.id}/approve", json={"body": "Hi Zephyrine, is the knee better?", "why": "tone", "share": True})
    f = actions.MessageFeedback
    assert db.execute(select(f.reason, f.body).where(f.action_id == a.id, f.template_id == first)).one() == ("personal", None)


def test_a_long_email_can_be_edited_and_a_long_text_cannot(client, db, visited, queued):
    only(db, add(db, 4, "skin", FACIAL), add(db, 4, "skin", FACIAL, channel="email", subject="A visit?"))
    p = visited((200, "Facial"), email="z@example.com", email_opt_in=True)
    mail = card(db, p, channel="email")
    assert client.post(f"/api/actions/{mail.id}/approve", json={"body": "word " * 400}).status_code == 200
    text = card(db, visited((200, "Facial")))
    assert client.post(f"/api/actions/{text.id}/approve", json={"body": "word " * 400}).status_code == 409


def test_a_shared_text_stays_shared_until_it_changes(client, db, visited, queued):
    only(db, add(db, 4, "skin", FACIAL))
    a = card(db, visited((200, "Facial"), first_name="Zephyrine"))
    client.post(f"/api/actions/{a.id}/approve", json={"body": "Hi Zephyrine, shall we plan a visit?", "why": "length", "share": True})
    actions.mark_failed(db, a, "provider error")
    client.post(f"/api/actions/{a.id}/approve", json={})
    assert feedback(db, a) == ("edited", "length", "Hi {first_name}, shall we plan a visit?")
    actions.mark_failed(db, a, "provider error")
    client.post(f"/api/actions/{a.id}/approve", json={"body": "Hi Zephyrine, how is your knee?"})  # a new text, and nobody shared it
    assert feedback(db, a) == ("edited", "length", None)


@pytest.mark.parametrize(("first", "last", "typed", "left"), [
    ("Marie-Claire", "Dupont Martin", "Bonjour Marie, Mme Dupont, à bientôt", "Bonjour […], Mme […], à bientôt"),
    ("Marie-Claire", "Dupont Martin", "Bonjour Marie Claire Dupont Martin !", "Bonjour {first_name} […] !"),
    ("Zoé", "Lefèvre", "Chère Zoe Lefevre, à très bientôt", "Chère {first_name} […], à très bientôt"),
    ("Zoe", "Lefevre", "Chère ZOÉ LEFÈVRE, à très bientôt", "Chère {first_name} […], à très bientôt"),
    ("Yann", "Le Gall", "Yann, le soin est prêt. Mme Gall", "{first_name}, le soin est prêt. Mme […]"),
    ("Ann", "O’Brien", "Ann O'Brien, annual visit?", "{first_name} […], annual visit?"),
    ("Zoé", "Roy", "Zoe\u0301 Roy, royal day?", "{first_name} […], royal day?"),
    ("Lœtitia", "Søren", "Loetitia Soren, LŒTITIA, loetitia_soren", "{first_name} […], {first_name}, {first_name}_[…]"),
    ("Loetitia", "Strauß", "Lœtitia Strauss, à bientôt", "{first_name} […], à bientôt"),
    ("Łukasz", "Name", "Lukasz, what a name", "{first_name}, what a […]"),
])
def test_names_are_taken_out_with_or_without_accents_and_in_part(client, db, visited, queued, first, last, typed, left):
    only(db, add(db, 4, "skin", FACIAL))
    a = card(db, visited((200, "Facial"), first_name=first, last_name=last))
    assert client.post(f"/api/actions/{a.id}/approve", json={"body": typed, "share": True}).status_code == 200
    assert feedback(db, a) == ("edited", None, left)


BOOK = "https://clinic.example/book"


@pytest.mark.parametrize(("typed", "left"), [
    (f"Book: {BOOK}?guest=ab-77&dob=1988-05-03", "Book: […]"),
    ("Book: www.clinic.example/p/ab77", "Book: […]"),
    ("Book: clinic.example/p/ab77", "Book: […]"),
    (f"Book: {BOOK}/ab77, or {BOOK}#ab77", "Book: […], or […]"),
    ("Book: WWW.CLINIC.EXAMPLE or clinic.Example?guest=ab", "Book: […] or […]"),
    ("Book...clinic.example:8080/p/ab77", "Book...[…]"),
    (f"Book: {BOOK} ?guest=ab-77", "Book: {booking_link} […]"),
    (f"Book here ({BOOK}). Thanks!", "Book here ({booking_link}). Thanks!"),
    ("We are open 10.30 to 5 p.m., rated 4.9/5... See you", "We are open 10.30 to 5 p.m., rated 4.9/5... See you"),
    ("Hi Ze\u200bphyrine, call 06/12/34/56/78", "Hi {first_name}, call […]"),
])
def test_only_the_clinics_own_links_stay_in_a_shared_text(client, db, tenant, visited, queued, typed, left):
    tenant.settings = {**(tenant.settings or {}), "booking_url": BOOK}
    only(db, add(db, 4, "skin", FACIAL + " {booking_link}"))
    a = card(db, visited((200, "Facial"), first_name="Zephyrine"))
    assert BOOK in a.draft_body
    assert client.post(f"/api/actions/{a.id}/approve", json={"body": typed, "share": True}).status_code == 200
    assert feedback(db, a) == ("edited", None, left)


def test_a_long_subject_does_not_stop_the_message(client, db, visited, queued):
    only(db, add(db, 4, "skin", FACIAL, channel="email", subject="A visit, {first_name}?"))
    a = card(db, visited((200, "Facial"), first_name="Al", email="al@example.com", email_opt_in=True), channel="email")
    assert client.post(f"/api/actions/{a.id}/approve", json={"subject": "Al " + "x" * 197, "share": True}).status_code == 200
    row = db.scalars(select(actions.MessageFeedback).where(actions.MessageFeedback.action_id == a.id)).one()
    assert row.subject.startswith("{first_name} xxx") and len(row.subject) == 200


def test_a_card_and_the_admin_page_say_who_approved_the_wording(client, db, visited, queued):
    only(db)
    t = add(db, 4, "skin", FACIAL, approve=False)
    assert client.post(f"{at(db)}/{t.id}/approve").status_code == 200
    old = add(db, 4, "skin", "Hi {first_name}, we would love to see you again at {clinic_name}. When could you come by?")  # by an owner
    cid = next(c["id"] for c in client.get(at(db)).json()["criteria"] if c["segment_key"] == "skin")
    shown = {m["id"]: (m["approved_by"], m["reviewed_by"]) for m in client.get(f"{at(db)}/criteria/{cid}").json()["messages"]}
    assert shown[str(old.id)] == ("clinic", "a@x.com") and shown[str(t.id)][0] == "avishkar" and "platform admin" not in shown[str(t.id)][1]
    old.status = "retired"
    a = card(db, visited((200, "Facial")))
    assert a.template_id == t.id and a.drafts["sms"]["made"]["approved_by"] == "avishkar"


def test_wording_from_the_clinic_becomes_a_template_that_follows_its_greeting_and_says_who_wrote_it(client, db, tenant, visited, queued):
    t = add(db, 4, "skin", FACIAL)
    t.source, t.job_id = "ai", uuid.uuid4()
    only(db, t)
    brand.save_voice(db, db.info["clinic"], brand.BrandVoice(greeting="Hello"), "o@x.com")
    a = card(db, visited((200, "Facial"), first_name="Zephyrine"))
    assert a.draft_body.startswith("Hello Zephyrine,") and a.drafts["sms"]["made"]["source"] == "ai"
    client.post(f"/api/actions/{a.id}/approve", json={"body": f"Hello Zephyrine, your skin may enjoy a visit to {tenant.name}. Shall we plan it?", "share": True})
    shared = feedback(db, a)[2]
    new = client.post(f"{at(db)}/{t.id}/edit", json={"body": shared}).json()
    assert new["body"] == "Hi {first_name}, your skin may enjoy a visit to {clinic_name}. Shall we plan it?"
    client.post(f"{at(db)}/{new['id']}/approve")
    b = card(db, visited((200, "Facial"), first_name="Ottoline"))
    assert b.draft_body.startswith("Hello Ottoline,") and b.drafts["sms"]["made"]["source"] == "ai_changed"


def test_a_text_staff_wrote_from_nothing_asks_for_no_feedback(client, db, visited, queued):
    only(db)
    a = card(db, visited((200, "Facial")))
    client.post(f"/api/actions/{a.id}/approve", json={"body": "Hi, shall we plan a visit?"})
    actions.mark_failed(db, a, "provider error")
    shown = next(c for c in client.get("/api/today").json()["cards"] if c["id"] == str(a.id))
    assert shown["ready"] and not shown["takes_feedback"]


def test_a_swapped_message_counts_as_feedback_and_the_last_decision_wins(client, db, visited, queued):
    x = add(db, 4, "skin", FACIAL)
    y = add(db, 4, "skin", "Hi {first_name}, we would love to see you again at {clinic_name}. When could you come by?")
    only(db, x, y)
    a = card(db, visited((200, "Facial")))
    first = a.template_id
    assert client.post(f"/api/actions/{a.id}/rewrite").json()["rewrite"] == "ok"
    second = a.template_id
    assert actions.feedback_counts(db, [x.id, y.id]) == {first: {"swapped": 1}}
    client.post(f"/api/actions/{a.id}/rewrite")
    assert a.template_id == first and client.post(f"/api/actions/{a.id}/approve").status_code == 200
    assert actions.feedback_counts(db, [x.id, y.id]) == {first: {"used": 1}, second: {"swapped": 1}}


def test_an_email_change_is_kept_without_the_sign_off(client, db, visited, queued):
    t = add(db, 4, "skin", FACIAL, channel="email", subject="A visit, {first_name}?")
    only(db, t)
    a = card(db, visited((200, "Facial"), first_name="Zephyrine", email="z@example.com", email_opt_in=True), channel="email")
    sign_off = a.draft_body.rsplit("\n\n", 1)[1]
    client.post(f"/api/actions/{a.id}/approve", json={"subject": "Zephyrine, a word", "body": f"Dear Zephyrine, come back soon.\n\n{sign_off}", "share": True})
    row = db.scalars(select(actions.MessageFeedback).where(actions.MessageFeedback.action_id == a.id)).one()
    assert (row.decision, row.reason, row.subject, row.body) == ("edited", None, "{first_name}, a word", "Dear {first_name}, come back soon.")


def test_a_message_staff_wrote_alone_is_not_feedback_on_a_template(client, db, visited, queued):
    only(db)
    a = card(db, visited((200, "Facial")))
    assert client.post(f"/api/actions/{a.id}/approve", json={"body": "Hi, shall we plan a visit?"}).status_code == 200
    assert db.scalars(select(actions.MessageFeedback).where(actions.MessageFeedback.action_id == a.id)).all() == []


def test_the_list_of_clinics_shows_the_state_of_their_messages(client, db, tenant):
    only(db)
    add(db, 4, "skin", FACIAL, approve=False)
    row = next(c for c in client.get("/api/admin/clinics").json() if c["id"] == str(tenant.id))
    assert row["messages"] == {"in_use": 0, "in_review": 1, "waiting_cards": 0}


def test_a_card_tells_staff_what_to_do_and_hides_the_template(client, db, visited, queued):
    only(db)
    a = card(db, visited((200, "Facial")))
    r = client.post(f"/api/actions/{a.id}/rewrite").json()
    assert r["rewrite"] == "no_template" and r["ready"] is False and "No approved message" in r["preview"]["text"]
    assert not {"template_id", "template_level"} & set(r)
    x = client.post(f"/api/actions/{a.id}/channels", json={"channels": ["email"]})
    assert x.status_code == 409 and x.json()["detail"] == "No approved message for this channel yet"
    assert client.post(f"/api/actions/{a.id}/approve").status_code == 409
    assert client.post(f"/api/actions/{a.id}/channels", json={"channels": ["call"]}).status_code == 200


def test_bulk_send_leaves_out_what_has_no_template(client, db, visited, queued):
    t = add(db, 4, "skin", FACIAL)
    only(db, t)
    a = card(db, visited((200, "Facial")))
    assert client.get("/api/today").json()["bulk"]["email"] == 0
    r = client.post("/api/actions/bulk-send", json={"channel": "email", "ids": [str(a.id)]}).json()
    assert r["sent"] == 0 and r["skipped"] == [{"reason": "No approved message yet", "count": 1}]
    r = client.post("/api/actions/bulk-send", json={"channel": "both", "ids": [str(a.id)]}).json()
    assert r["sent"] == 1 and r["messages"] == 1  # the text goes, the email has no template


def test_do_not_contact_over_the_api(client, db, visited, queued):
    p = visited((200, "Facial"))
    a = card(db, p)
    r = client.post(f"/api/patients/{p.id}/suppression", json={}).json()
    assert r == {"reason": "clinic_flag", "cards_withdrawn": 1} and a.status == "withdrawn"
    assert client.delete(f"/api/patients/{p.id}/suppression").json() == {"reason": None}
    assert client.post(f"/api/patients/{uuid.uuid4()}/suppression", json={}).status_code == 404


def test_a_late_client_is_not_told_that_the_visit_is_coming_up_soon(db, visited):
    """The first run after an import finds clients whose due date has passed: "it will soon be time" would be wrong."""
    db.query(MessageTemplate).delete()
    soon = add(db, 5, "universal", "Hi {first_name}, it will soon be time to visit {clinic_name}. Shall we plan it?", purpose="reminder")
    p = visited((60, "Facial"))
    late = {"service": "Facial", "due_on": (NOW - timedelta(days=30)).date().isoformat()}
    a = card(db, p, kind="nurture_reminder", meta=late)
    assert a.template_id is None  # better no message than a wrong one
    now_ = add(db, 5, "universal", "Hi {first_name}, now is a good time for your next visit to {clinic_name}. Which day suits you?", purpose="followup")
    assert a.status == "pending_ai"  # approving the right wording sends the card back to be filled
    templates.write_action(db, a.id, NOW)
    assert a.template_id == now_.id

    early = {"service": "Facial", "due_on": (NOW + timedelta(days=5)).date().isoformat()}
    assert card(db, visited((20, "Facial")), kind="nurture_reminder", meta=early).template_id == soon.id


def test_messages_by_treatment_make_one_criteria_per_reason_and_group(client, db, visited, monkeypatch):
    visited((40, "HydraFacial"), (200, "Korean facial"), (300, "Botox"), (350, "Dermal filler"), (400, "CoolSculpting"), (500, "Semaglutide"))
    monkeypatch.setattr(pool.ai_agent, "draft_templates",
                        lambda spec: pytest.fail("making the criteria must not call the AI"))
    monkeypatch.setattr(pool.ai_agent, "draft_template_set",
                        lambda specs: pytest.fail("making the criteria must not call the AI"))

    everyone = pool.list_criteria(db, db.info["clinic"])  # a clinic may start with criteria for everyone
    plan = client.get(f"{at(db)}/treatments").json()
    # two facials are one kind; an unknown service and a treatment we do not write about have none
    assert plan["kinds"] == ["antiwrinkle", "filler", "facial"]
    # the injectables share one group, and a clinic without packages gets no package messages
    assert [g["key"] for g in plan["groups"]] == ["injectables", "facial|any|any"]
    assert plan["criteria"] == 10 and [len(g["missing"]) for g in plan["groups"]] == [10, 10]
    assert plan["left_today"] == pool.AI_REQUESTS_A_DAY
    assert pool.list_criteria(db, db.info["clinic"]) == everyone  # looking changes nothing

    client.post(f"{at(db)}/treatments")
    rows = [c for c in pool.list_criteria(db, db.info["clinic"]) if c not in everyone]
    assert len(rows) == 10 and {c.segment_key for c in rows} == {"facial|any|any", "injectables"}
    assert "package" not in {c.purpose for c in rows}
    client.post(f"{at(db)}/treatments")
    assert len(pool.list_criteria(db, db.info["clinic"])) == 10 + len(everyone)


def test_every_injectable_is_sensitive():
    """They share one set of messages because the AI is never told which one it writes for."""
    assert all(i.sensitive for i in segments.TREATMENTS.values() if i.category == "injectables")


def test_package_messages_are_drafted_for_a_clinic_that_sells_packages(client, db, visited):
    p = visited((40, "HydraFacial"))
    patients.upsert_package(db, db.info["clinic"], "test", "k1", patient_id=p.id, kind="package", name="Facial x5",
                            sessions_remaining=4)
    assert client.get(f"{at(db)}/treatments").json()["criteria"] == 6


def test_messages_by_treatment_leave_archived_criteria_alone(client, db, visited):
    visited((40, "HydraFacial"))
    client.post(f"{at(db)}/treatments")
    gone = pool.find_criteria(db, db.info["clinic"], "reactivation", "facial|any|any")
    assert client.post(f"{at(db)}/criteria/{gone.id}/archive").status_code == 200

    plan = client.post(f"{at(db)}/treatments").json()
    assert plan["criteria"] == 4 and "reactivation" not in {m[0] for m in plan["groups"][0]["missing"]}
    assert pool.find_criteria(db, db.info["clinic"], "reactivation", "facial|any|any") is None


def test_messages_by_treatment_ask_only_for_what_is_missing(client, db, visited):
    visited((40, "HydraFacial"))
    add(db, 2, "facial|any|any", "Hi {first_name}, your skin may like some care. {clinic_name} is here.", approve=False)
    assert len(client.get(f"{at(db)}/treatments").json()["groups"][0]["missing"]) == 9


def test_one_ai_call_drafts_a_whole_group(client, db, visited, monkeypatch):
    visited((40, "HydraFacial"))
    monkeypatch.setattr(pool.ai_agent, "ai_on", lambda **kw: True)
    calls = []

    def answer(specs):
        calls.append(specs)
        words = {"reactivation": "it has been a while", "reminder": "your next visit is coming up", "followup": "shall we plan it",
                 "thanks": "thank you for coming", "review": "tell us what you think"}
        tail = {"sms": "Reply to this message and we will help.", "email": "Just answer this email, and we will find a good time."}
        out = [[TemplateDraft(subject="A note for you" if s.channel == "email" else "",
                              body=f"Hi {{first_name}}, {words[s.purpose]}. {{clinic_name}} is here. {tail[s.channel]}")] for s in specs]
        out[-1] = []  # the AI left one out
        return out

    monkeypatch.setattr(pool.ai_agent, "draft_template_set", answer)
    client.post(f"{at(db)}/treatments")
    batch = client.post(f"{at(db)}/treatments/requests", json={"group": "facial|any|any"}).json()["id"]
    jobs = db.query(TemplateJob).filter(TemplateJob.batch_id == uuid.UUID(batch)).all()
    assert len(jobs) == 10 and {j.status for j in jobs} == {"ready"} and calls == []
    # one call counts once, and none of its parts can be sent on its own
    assert client.get(f"{at(db)}/treatments").json()["left_today"] == pool.AI_REQUESTS_A_DAY - 1
    assert client.post(f"{at(db)}/jobs/{jobs[0].id}/run").status_code == 409

    result = client.post(f"{at(db)}/treatments/requests/{batch}/run").json()
    assert result == {"kept": 9, "status": "done"} and len(calls) == 1
    assert sorted(j.status for j in jobs) == ["done"] * 9 + ["failed"]
    assert len(client.get(f"{at(db)}/treatments").json()["groups"][0]["missing"]) == 1
    assert client.post(f"{at(db)}/treatments/requests/{batch}/run").status_code == 409
    assert client.post(f"{at(db)}/treatments/requests/{uuid.uuid4()}/run").status_code == 404


def test_a_group_cannot_be_asked_for_when_the_day_is_used_up(client, db, visited, monkeypatch):
    visited((40, "HydraFacial"))
    monkeypatch.setattr(pool.ai_agent, "ai_on", lambda **kw: True)
    monkeypatch.setattr(pool, "AI_REQUESTS_A_DAY", 0)
    r = client.post(f"{at(db)}/treatments/requests", json={"group": "facial|any|any"})
    assert r.status_code == 409 and "many times today" in r.json()["detail"]
    assert client.post(f"{at(db)}/treatments/requests", json={"group": "peel|any|any"}).status_code == 409
