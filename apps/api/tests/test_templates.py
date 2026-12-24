"""The template pool: segments, the ladder, checks, versions, choosing a template, and the last check before sending."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import get_db
from app.core.security import Principal, current_admin, current_principal, require_owner
from app.main import create_app
from app.modules import actions, brand, nurture, outreach, patients, rules, templates
from app.modules.ai_agent import TemplateDraft, TemplateSpec
from app.modules.templates import MessageTemplate, checks, segments
from app.modules.templates import service as pool
from app.modules.templates.starters import STARTERS
from app.modules.tenancy import merge_settings

NOW = datetime(2026, 11, 28, 19, 0, tzinfo=timezone.utc)  # 12:00 in Phoenix: not quiet hours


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
    t = pool.create(db, purpose=purpose, channel=channel, language=language, level=level, key=key, subject=subject, body=body, by="a@x.com")
    if approve:
        pool.approve(db, t.id, "a@x.com")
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
    for level, key in segments.ladder(t):
        segments.parse_key(level, key)  # every key can be read back


@pytest.mark.parametrize("level, key", [(1, "facial|6-9m|t2"), (2, "Ana|6-9m|t2"), (3, "skin|2026-01-01"), (4, "Ana"), (5, "x"), (0, "skin")])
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
    assert have == {(p, lang, ch) for p in set(pool.PURPOSES.values()) for lang in ("en", "fr") for ch in ("sms", "email")}
    for p, lang, ch in have:  # at least one that any clinic can use, with no booking link and no visit date on record
        need = {"first_name", "clinic_name", "treatment_name"} | ({"review_link"} if p == "review" else set())
        assert any(set(checks.slots_in(s["subject"], s["body"])) <= need for s in STARTERS if (s["purpose"], s["language"], s["channel"]) == (p, lang, ch))


@pytest.mark.parametrize("body, why", [
    ("Hi {first_name}, time for Botox at {clinic_name}. Shall we plan it?", "prescription medicine"),
    ("Hi {first_name}, call {phone} at {clinic_name} and we will help you.", "Unknown slot"),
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
    pool.retire(db, t2.id)
    a.status = "pending_ai"
    templates.write_action(db, a.id, NOW)
    assert (a.template_id, a.template_level) == (t4.id, 4) and "another facial at" in a.draft_body
    pool.approve(db, waiting.id, "a@x.com")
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
    assert pool._treatment(db, a, patients.get_patient(db, a.tenant_id, a.patient_id))[0] == "facial"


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
    assert pool.approve(db, german.id, "a@x.com") == []  # another language helps nobody here
    t = add(db, 4, "skin", FACIAL, approve=False)
    assert pool.approve(db, t.id, "a@x.com") == [a.id] and a.status == "pending_ai"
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
    v2 = pool.edit(db, t.id, subject=None, body="Hi {first_name}, {clinic_name} would be glad to see you for a visit. Shall we find a day?", by="b@x.com")
    assert (v2.family_id, v2.version, v2.status) == (t.family_id, 2, "in_review")
    assert t.status == "approved" and t.body == old_body
    assert pool.approve(db, v2.id, "b@x.com") == [a.id]  # the unsent card gets the new wording
    assert t.status == "retired" and v2.status == "approved"
    templates.write_action(db, a.id, NOW)
    assert a.template_id == v2.id


def test_rejected_and_retired_templates_cannot_be_approved(db):
    t = add(db, 4, "skin", FACIAL, approve=False)
    with pytest.raises(templates.TemplateError, match="Say why"):
        pool.reject(db, t.id, " ", "a@x.com")
    pool.reject(db, t.id, "Too stiff", "a@x.com")
    for fn in (pool.approve, lambda d, i, b: pool.edit(d, i, subject=None, body=FACIAL + " Thank you", by=b)):
        with pytest.raises(templates.TemplateError):
            fn(db, t.id, "a@x.com")


# ---------- the last check ----------

def test_a_template_retired_after_approval_is_not_sent_and_the_card_comes_back(db, tenant, visited):
    t = add(db, 4, "skin", FACIAL)
    a = card(db, visited((200, "Facial")))
    actions.approve(db, tenant.id, a.id, "s@x.com")
    pool.retire(db, t.id)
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
    job = pool.generate(db, purpose="reactivation", channel="sms", language="en", level=2, key="facial|6-9m|t2", by="a@x.com")
    assert seen[0].treatment == "facial" and seen[0].count == 3
    assert job.kept == 1 and [d["reasons"][0][:20] for d in job.dropped] == ["Names a prescription", "Uses a slot this seg"]
    made = db.scalars(select(MessageTemplate).where(MessageTemplate.job_id == job.id)).all()
    assert [(t.status, t.source) for t in made] == [("in_review", "ai")]  # never used before a person approves it


def test_generation_stops_when_a_segment_has_enough_or_the_ai_is_off(db):
    with pytest.raises(templates.TemplateError, match="AI is off"):
        pool.generate(db, purpose="reactivation", channel="sms", language="en", level=4, key="skin", by="a@x.com")
    add(db, 4, "skin", FACIAL)
    with pytest.raises(templates.TemplateError, match="enough"):
        pool.generate(db, purpose="reactivation", channel="sms", language="en", level=4, key="skin", by="a@x.com")


def test_coverage_counts_patients_per_segment_and_hides_small_ones(db, tenant, visited):
    for _ in range(pool.OWN_TEMPLATES_FROM):
        visited((200, "Facial"))
    visited((400, "Massage"))
    add(db, 4, "skin", FACIAL)
    rows = {r["segment_key"]: r for r in pool.coverage(db, now=NOW) if r["language"] == "en"}
    assert rows["facial|6-9m|t1|injector"]["patients"] == 10 and rows["skin"]["sms"]["approved"] == 1
    assert rows["universal"]["patients"] >= 11 and not any(k.startswith(("massage", "wellness")) for k in rows)


# ---------- the API ----------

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


@pytest.fixture
def queued(monkeypatch):
    out = []
    monkeypatch.setattr(actions.service, "enqueue", lambda q, path, payload, task_id=None, run_at=None: out.append((payload, task_id)))
    return out


def test_clinics_cannot_reach_the_pool(client):
    for method, path in (("get", ""), ("get", "/coverage"), ("post", "/starters"), ("post", "/generate"), ("post", f"/{uuid.uuid4()}/approve"),
                         ("post", f"/{uuid.uuid4()}/retire")):
        assert getattr(client, method)(f"/api/admin/templates{path}").status_code in (401, 403), path


def test_review_flow_over_the_api(client, db, visited, queued):
    client.app.dependency_overrides[current_admin] = lambda: "admin@example.com"
    only(db)
    a = card(db, visited((200, "Facial")))
    base = {"purpose": "reactivation", "channel": "sms", "language": "en", "level": 4, "segment_key": "skin"}
    assert client.post("/api/admin/templates", json={**base, "body": "Hi {first_name}, Botox at {clinic_name}!"}).status_code == 409
    t = client.post("/api/admin/templates", json={**base, "body": FACIAL}).json()
    assert t["status"] == "in_review" and t["required_slots"] == ["first_name", "clinic_name", "treatment_name"]
    page = client.get("/api/admin/templates?status=in_review").json()
    assert [x["id"] for x in page["templates"]] == [t["id"]] and page["waiting_cards"] == 1 and page["ai_on"] is False
    r = client.post(f"/api/admin/templates/{t['id']}/approve").json()
    assert r["cards_written_again"] == 1
    payload, name = queued[-1]
    assert payload == {"action_id": str(a.id)} and name != f"ai-{a.id}"  # Cloud Tasks refuses a name it has seen
    assert client.post(f"/api/admin/templates/{t['id']}/approve").status_code == 409
    assert client.post(f"/api/admin/templates/{uuid.uuid4()}/approve").status_code == 404
    assert client.get("/api/admin/templates/coverage").status_code == 200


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
