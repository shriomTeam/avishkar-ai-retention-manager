"""Call scripts come from the clinic's approved pool, like texts and emails. Without one, staff see the standard script."""

from datetime import date, timedelta

import pytest

from app.modules import actions, brand, templates
from app.modules.ai_agent import TemplateDraft
from app.modules.templates import checks, segments
from app.modules.templates import service as pool
from tests.test_templates import NOW, _clinic, add, ask_ai, at, card, client, only, visited  # noqa: F401

SCRIPT = "Hi {first_name}, this is {clinic_name}. Our team would be glad to welcome you back. Shall we find a day for you?"
OTHER = "Hi {first_name}, this is {clinic_name}. We are planning the coming weeks and thought of you. Is there a day that works?"


def script(a):
    return a.drafts["call"]["script"]


def test_an_approved_script_is_filled_in_by_our_code(db, tenant, visited):  # noqa: F811
    only(db)
    t = add(db, 5, "universal", SCRIPT, channel="call")
    a = card(db, visited((200, "Facial")), channel="call")
    assert a.call_script == f"Hi Ana, this is {tenant.name}. Our team would be glad to welcome you back. Shall we find a day for you?"
    assert a.template_id == t.id and a.channel == "call" and a.block_reason is None
    assert actions.how_made(a, "call")["details"] == {"first_name": "Ana", "clinic_name": tenant.name}


def test_without_an_approved_script_staff_still_get_the_standard_one(db, visited):  # noqa: F811
    only(db)
    add(db, 5, "universal", SCRIPT, channel="call", approve=False)  # waiting for approval: not used
    a = card(db, visited((200, "Facial")), channel="call")
    assert a.call_script.startswith("Hello Ana,") and a.template_id is None
    assert actions.how_made(a, "call") == {"standard": True}


def test_the_most_specific_script_wins_and_may_be_used_again(db, visited):  # noqa: F811
    only(db)
    add(db, 5, "universal", SCRIPT, channel="call")
    t = add(db, 4, "skin", OTHER, channel="call")
    p = visited((200, "Facial"))
    a = card(db, p, channel="call")
    assert a.template_id == t.id
    a.status, a.approved_at = "done", NOW - timedelta(days=30)
    db.flush()
    assert card(db, p, channel="call", cooldown_days=0).template_id == t.id  # a text would not be repeated for 18 months


def test_approving_and_stopping_a_script_changes_only_the_script_on_waiting_cards(db, tenant, visited):  # noqa: F811
    call, text = card(db, visited((200, "Facial")), channel="call"), card(db, visited((200, "Facial")))
    text.draft_body, text.edited = "Hi Ana, written by Sam", True
    only(db)
    t = add(db, 5, "universal", SCRIPT, channel="call")
    for a in (call, text):
        assert "welcome you back" in script(a) and a.status == "awaiting_approval"
    assert call.call_script == script(call) and call.template_id == t.id
    assert (text.channel, text.draft_body, text.edited) == ("sms", "Hi Ana, written by Sam", True)

    new = pool.edit(db, tenant.id, t.id, subject=None, body=OTHER, by="a@x.com")
    assert "welcome you back" in script(call)  # the old one stays until the new one is approved
    assert pool.approve(db, tenant.id, new.id, "a@x.com") == [] and t.status == "retired"
    assert "planning the coming weeks" in script(call) and "planning the coming weeks" in script(text)

    assert pool.retire(db, tenant.id, new.id) == []
    assert script(call).startswith("Hello Ana,") and call.template_id is None and actions.how_made(call, "call") == {"standard": True}


def test_a_nurture_call_uses_the_follow_up_script_and_gets_no_message(db, tenant, visited):  # noqa: F811
    t = add(db, 4, "skin", OTHER, channel="call", purpose="followup")
    meta = {"service": "Facial", "treatment": "Facial", "due_on": date(2026, 11, 1).isoformat(), "instructions": "Ask about her holiday"}
    a = card(db, visited((40, "Facial")), kind="nurture_call", channel="call", meta=meta)
    assert set(a.drafts) == {"call"} and a.template_id == t.id
    assert a.call_script.endswith("\n\nAsk about her holiday")


def test_a_new_follow_up_script_reaches_a_late_reminder(db, visited):  # noqa: F811
    a = card(db, visited((40, "Facial")), kind="nurture_reminder", meta={"service": "Facial", "due_on": "2026-11-01"})
    add(db, 4, "skin", OTHER, channel="call", purpose="followup")
    assert "planning the coming weeks" in script(a)


def test_kinds_without_a_purpose_keep_their_own_script(db, visited):  # noqa: F811
    add(db, 5, "universal", SCRIPT, channel="call")
    a = card(db, visited((20, "Facial")), kind="membership_upsell", channel="call")
    assert "membership" in script(a) and set(a.drafts) == {"call"}


def test_the_clinic_greeting_is_used(db, tenant, visited):  # noqa: F811
    only(db)
    brand.save_voice(db, tenant.id, brand.BrandVoice(greeting="Dear"), "o@x.com")
    add(db, 5, "universal", SCRIPT, channel="call")
    assert card(db, visited((200, "Facial")), channel="call").call_script.startswith("Dear Ana, this is")


@pytest.mark.parametrize("body, why", [
    (SCRIPT + " {booking_link}", "cannot hold a link"), ("Hi {first_name}, this is {clinic_name}. Shall we plan your Botox with you?", "prescription medicine"),
    ("Hi {first_name}, we would love to see you again. Is there a day for you?", "sender is missing")])
def test_the_checks_read_a_script_too(body, why):
    assert any(why in x for x in checks.problems(subject=None, body=body, channel="call", language="en"))
    assert checks.problems(subject=None, body=SCRIPT, channel="call", language="en") == []


def test_the_ai_drafts_a_script_from_fixed_choices_without_links(db, monkeypatch):
    asked = []
    monkeypatch.setattr(pool.ai_agent, "ai_on", lambda **k: True)
    monkeypatch.setattr(pool.ai_agent, "draft_templates", lambda spec: asked.append(spec) or [TemplateDraft(subject="x", body=OTHER)])
    job = ask_ai(db, purpose="review", channel="call", language="en", level=4, key="skin", by="a@x.com", booking_link=True)
    assert job.kept == 1 and set(asked[0].slots) == {"first_name", "clinic_name", "treatment_name"}


def test_admin_writes_and_approves_a_script_and_the_card_shows_it(db, client, visited):  # noqa: F811
    only(db)
    a = card(db, visited((200, "Facial")), channel="call")
    db.commit()
    c = pool.find_criteria(db, a.tenant_id, "reactivation", segments.UNIVERSAL)
    made = client.post(f"{at(db)}/criteria/{c.id}/messages", json={"channel": "call", "subject": None, "body": SCRIPT})
    assert made.status_code == 201 and made.json()["channel"] == "call"
    r = client.post(f"{at(db)}/{made.json()['id']}/approve")
    assert r.status_code == 200 and r.json()["cards_written_again"] == 0
    db.refresh(a)
    shown = next(x for x in client.get("/api/today").json()["cards"] if x["id"] == str(a.id))["previews"][0]
    assert "welcome you back" in shown["script"] and shown["made"]["approved_by"] == "avishkar"


def test_the_starters_bring_a_script_for_every_purpose(db, tenant):
    rows = [t for t in pool.in_review(db, tenant.id, "en") if t.channel == "call"]
    if not rows:  # the test clinic starts with the starters approved
        rows = [t for p in set(pool.PURPOSES.values()) for t in pool._siblings(db, tenant.id, p, "call", "en", 5, segments.UNIVERSAL)]
    assert {t.purpose for t in rows} == set(templates.service.PURPOSES.values())
