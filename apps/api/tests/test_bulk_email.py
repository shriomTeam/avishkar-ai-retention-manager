"""Bulk email to dormant patients: who is left out, placeholders, no double sends, unsubscribe, quiet hours, batches.
A fake provider records every email, so nothing real is ever sent."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_db
from app.core.message_rules import MedicineNamed
from app.core.security import Principal, current_principal
from app.main import create_app
from app.modules import actions, outreach, patients, tenancy
from app.modules.campaigns import service as csvc
from app.modules.campaigns import templating
from app.modules.outreach.providers import ProviderError
from app.modules.tenancy import list_users

NOON = datetime(2026, 11, 2, 19, 0, tzinfo=timezone.utc)   # 12:00 in Phoenix: sending is allowed
NIGHT = datetime(2026, 11, 3, 8, 0, tzinfo=timezone.utc)   # 01:00 in Phoenix: quiet hours


class Recorder:
    name = "mock"

    def __init__(self):
        self.calls, self.fail = [], None

    def send(self, to, subject, body, from_name, from_email=None, **kw):
        if self.fail:
            raise ProviderError(self.fail, permanent=True)
        self.calls.append(dict(to=to, subject=subject, body=body, **kw))
        return f"mock-{len(self.calls)}"


@pytest.fixture
def mail(monkeypatch):
    r = Recorder()
    monkeypatch.setattr("app.modules.outreach.service.get_email_provider", lambda: r)
    monkeypatch.setattr("app.modules.outreach.get_email_provider", lambda: r)
    return r


def dormant(db, make_patient, days=200, spend=100, **kw):
    p = make_patient(**kw)
    p.segment, p.visit_count = "dormant", 2
    p.last_visit_at = datetime.now(timezone.utc) - timedelta(days=days)
    p.ltv = Decimal(spend)
    db.flush()
    return p


T = csvc.Template(subject="We miss you, {first_name}", body="Hi {first_name}, {clinic_name} would love to see you.")
ALL = csvc.Selection(all=True)


def run(db, tenant, user="owner@example.com", request_id=None, template=T, sel=ALL, expected=None):
    return csvc.create(db, tenant, user, request_id or uuid.uuid4(), template, sel, expected)


def deliver(db, campaign, now=NOON):
    """What the queue does: send every waiting card of the campaign."""
    ids = list(db.scalars(select(actions.Action.id).where(actions.Action.campaign_id == campaign.id)))
    return [outreach.send_action(db, i, now) for i in ids]


def test_a_campaign_that_names_a_medicine_asks_first(db, tenant, make_patient, mail):
    dormant(db, make_patient)
    botox = csvc.Template(subject="Botox week", body="Hi {first_name}, {clinic_name} has times free.")
    with pytest.raises(MedicineNamed):
        run(db, tenant, template=botox)
    campaign, created = csvc.create(db, tenant, "owner@example.com", uuid.uuid4(), botox, ALL, confirm_medicine=True)
    assert created and campaign.recipients == 1


def test_no_campaign_while_messages_are_paused(db, tenant, make_patient, mail):
    dormant(db, make_patient)
    tenancy.set_sending_paused(db, tenant, True)
    with pytest.raises(csvc.CampaignError, match="paused"):
        run(db, tenant)


# ---------- who is left out (decided on the server) ----------

def test_each_exclusion_reason(db, tenant, make_patient):
    ok = [dormant(db, make_patient), dormant(db, make_patient)]
    no_consent = dormant(db, make_patient, email_opt_in=False)
    unsub = dormant(db, make_patient)
    unsub.email_opted_out_at = datetime.now(timezone.utc)
    no_email = dormant(db, make_patient, email=None)
    bad_email = dormant(db, make_patient, email="not-an-email")
    booked = dormant(db, make_patient)
    booked.next_appt_at = datetime.now(timezone.utc) + timedelta(days=5)
    skipped = dormant(db, make_patient)
    a = actions.create_action(db, skipped, "outreach", score=50, cooldown_days=0)
    a.status = "awaiting_approval"
    actions.skip(db, tenant.id, a.id, "u@example.com", "wrong_number")
    recent = dormant(db, make_patient)
    b = actions.create_action(db, recent, "outreach", score=50, cooldown_days=0)
    b.status, b.sent_at = "sent", datetime.now(timezone.utc) - timedelta(days=3)
    db.flush()

    rows = patients.query_segment(db, tenant.id, "dormant")[0]
    verdicts = csvc.classify(db, tenant, rows, datetime.now(timezone.utc))
    assert {p.id for p in ok} == {pid for pid, r in verdicts.items() if r is None}
    assert verdicts[no_consent.id] == "no_consent" and verdicts[unsub.id] == "unsubscribed"
    assert verdicts[no_email.id] == "no_email" and verdicts[bad_email.id] == "no_email"
    assert verdicts[booked.id] == "future_booking" and verdicts[skipped.id] == "skipped"
    assert verdicts[recent.id] == "contacted_recently"

    c, created = run(db, tenant, expected=2)
    assert created and c.recipients == 2
    queued = {a.patient_id for a in db.scalars(select(actions.Action).where(actions.Action.campaign_id == c.id))}
    assert queued == {p.id for p in ok}
    assert c.excluded == {"no_consent": 1, "unsubscribed": 1, "no_email": 2, "future_booking": 1, "skipped": 1,
                          "contacted_recently": 1}


def test_the_server_ignores_ids_that_should_be_excluded_or_are_not_dormant(db, tenant, make_patient):
    good = dormant(db, make_patient)
    refuses = dormant(db, make_patient, email_opt_in=False)
    active = make_patient()  # not dormant at all
    c, _ = run(db, tenant, sel=csvc.Selection(ids=[good.id, refuses.id, active.id]))
    queued = {a.patient_id for a in db.scalars(select(actions.Action).where(actions.Action.campaign_id == c.id))}
    assert queued == {good.id}


def test_nobody_eligible_is_an_error(db, tenant, make_patient):
    dormant(db, make_patient, email_opt_in=False)
    with pytest.raises(csvc.CampaignError, match="Nobody"):
        run(db, tenant)


def test_deselected_patients_are_left_out(db, tenant, make_patient):
    a, b, c3 = (dormant(db, make_patient) for _ in range(3))
    camp, _ = run(db, tenant, sel=csvc.Selection(all=True, deselected=[b.id]))
    queued = {x.patient_id for x in db.scalars(select(actions.Action).where(actions.Action.campaign_id == camp.id))}
    assert queued == {a.id, c3.id}


def test_select_all_covers_every_dormant_patient_not_just_200(db, tenant, make_patient):
    for i in range(230):
        dormant(db, make_patient, days=400 + i, spend=i)  # includes patients dormant over a year
    page = csvc.dormant_page(db, tenant, None, 0, 100)
    assert page["total"] == 230 and page["eligible"] == 230 and len(page["rows"]) == 100
    assert len(csvc.dormant_page(db, tenant, None, 200, 100)["rows"]) == 30
    assert len(csvc.resolve(db, tenant, ALL)) == 230
    c, _ = run(db, tenant)
    assert c.recipients == 230


def test_search_and_select_all_matching(db, tenant, make_patient):
    for name in ("Marie", "Marion", "Paul"):
        dormant(db, make_patient, first_name=name)
    assert csvc.dormant_page(db, tenant, "mari", 0, 50)["total"] == 2
    assert len(csvc.resolve(db, tenant, csvc.Selection(all=True, search="mari"))) == 2
    assert csvc.dormant_page(db, tenant, "50%", 0, 50)["total"] == 0  # % and _ are plain characters


def test_a_campaign_cannot_be_bigger_than_the_cap(db, tenant, make_patient, monkeypatch):
    monkeypatch.setattr(get_settings(), "bulk_email_max_recipients", 2)
    for _ in range(3):
        dormant(db, make_patient)
    with pytest.raises(csvc.CampaignError, match="At most 2"):
        run(db, tenant)


def test_stale_confirm_numbers_are_refused(db, tenant, make_patient):
    dormant(db, make_patient)
    dormant(db, make_patient)
    with pytest.raises(csvc.CampaignError) as e:
        run(db, tenant, expected=5)
    assert e.value.status == 409


# ---------- placeholders ----------

@pytest.mark.parametrize("subject,body,fragment", [
    ("Hi {firstname}", "Hello", "{firstname}"),
    ("Hi", "Hello {last_name} and {first_name}", "{last_name}"),
    ("Hi", "Click {unsubscribe_url}", "{unsubscribe_url}"),
    ("Hi", "Hello {{first_name}}", "single braces"),
    ("", "Hello", "subject is empty"),
    ("Hi", "   ", "message is empty"),
    ("Line one\nline two", "Hello", "one line"),
])
def test_bad_templates_are_rejected_before_anything_is_queued(db, tenant, make_patient, subject, body, fragment):
    dormant(db, make_patient)
    with pytest.raises(csvc.CampaignError, match=fragment.replace("{", r"\{").replace("}", r"\}")):
        run(db, tenant, template=csvc.Template(subject=subject, body=body))
    assert db.scalar(select(actions.Action).where(actions.Action.kind == "bulk_email")) is None


def test_placeholders_with_spaces_and_css_braces(db, tenant):
    assert templating.check("Hi { first_name }", "p{margin:0} {clinic_name}") == []
    assert templating.placeholders_in("a{color:red}b{first_name}") == ["first_name"]


def test_missing_first_name_gets_a_neutral_greeting_never_a_raw_placeholder(db, tenant, make_patient, mail):
    nameless = dormant(db, make_patient, first_name="", last_name="")
    digits = dormant(db, make_patient, first_name="1234")
    named = dormant(db, make_patient, first_name="Léa")
    c, _ = run(db, tenant)
    deliver(db, c)
    by = {m["to"]: m for m in mail.calls}
    assert len(mail.calls) == 3
    assert by[nameless.email]["subject"] == "We miss you, there" and by[nameless.email]["body"].startswith("Hi there,")
    assert by[digits.email]["subject"] == "We miss you, there"
    assert by[named.email]["subject"] == "We miss you, Léa"
    for m in mail.calls:
        assert "{" not in m["subject"] and "{" not in m["body"].split("--")[0]
        assert "Test Clinic" in m["body"]


def test_french_clinic_greetings(db, tenant, make_patient, mail):
    tenant.settings = {"language": "fr"}
    p = dormant(db, make_patient, first_name="")
    t = csvc.Template(subject="Bonjour {first_name}", body="Bonjour {first_name}, {clinic_name} pense à vous. Cher {first_name},")
    c, _ = run(db, tenant, template=t)
    deliver(db, c)
    m = mail.calls[0]
    # "Bonjour {first_name}" with no name becomes plain "Bonjour" (not "Bonjour there"); "Cher {first_name}" too
    assert m["to"] == p.email and m["subject"] == "Bonjour" and m["body"].startswith("Bonjour, Test Clinic pense à vous.")
    text = m["body"].split("--")[0]  # before the footer, whose link is a random token
    assert "Cher" not in text and text.count("Bonjour") == 2
    assert "désabonnez-vous" in m["body"]


def test_a_name_cannot_smuggle_in_a_placeholder(db, tenant, make_patient, mail):
    dormant(db, make_patient, first_name="{clinic_name}")
    c, _ = run(db, tenant)
    deliver(db, c)
    assert "{" not in mail.calls[0]["subject"]


# ---------- HTML ----------

def test_html_is_cleaned_and_gets_a_text_version(db, tenant, make_patient, mail):
    dormant(db, make_patient, first_name="Ana")
    html = ('<html><head><title>x</title><style>p{color:red}</style></head><body>'
            '<script>alert(1)</script><p onclick="evil()">Hi {first_name}</p>'
            '<a href="javascript:alert(1)">bad</a> <a href="https://example.com/book">Book</a>'
            '<img src="data:text/html;base64,AAA"><form action="x"><input></form></body></html>')
    c, _ = run(db, tenant, template=csvc.Template(subject="Hello", body=html, is_html=True))
    deliver(db, c)
    m = mail.calls[0]
    assert "<script" not in m["html"] and "onclick" not in m["html"] and "javascript:" not in m["html"]
    assert "<form" not in m["html"] and "data:" not in m["html"] and "<style" not in m["html"]
    assert "Hi Ana" in m["html"] and 'href="https://example.com/book"' in m["html"]
    assert "Hi Ana" in m["body"] and "Book (https://example.com/book)" in m["body"]  # the text version
    assert m["own_unsubscribe"] is True


# ---------- no double sends ----------

def test_the_same_request_twice_queues_one_campaign(db, tenant, make_patient, mail):
    for _ in range(3):
        dormant(db, make_patient)
    rid = uuid.uuid4()
    first, created1 = run(db, tenant, request_id=rid)
    second, created2 = run(db, tenant, request_id=rid)
    assert created1 and not created2 and first.id == second.id
    assert db.scalars(select(actions.Action).where(actions.Action.kind == "bulk_email")).all().__len__() == 3
    deliver(db, first)
    deliver(db, second)  # a retried queue task
    assert len(mail.calls) == 3


def test_one_card_cannot_be_sent_twice(db, tenant, make_patient, mail):
    dormant(db, make_patient)
    c, _ = run(db, tenant)
    [card] = list(db.scalars(select(actions.Action).where(actions.Action.campaign_id == c.id)))
    assert outreach.send_action(db, card.id, NOON) == "sent"
    assert outreach.send_action(db, card.id, NOON) == "noop"
    assert len(mail.calls) == 1


def test_a_new_request_for_the_same_patients_is_blocked_by_the_14_day_rule(db, tenant, make_patient, mail):
    dormant(db, make_patient)
    first, _ = run(db, tenant)
    deliver(db, first)
    with pytest.raises(csvc.CampaignError, match="Nobody"):
        run(db, tenant)  # a different request id, same patient: already contacted
    assert len(mail.calls) == 1


def test_double_click_over_http(db, tenant, make_patient, mail, monkeypatch):
    queued = []
    monkeypatch.setattr("app.modules.actions.service.enqueue", lambda *a, **k: queued.append(k.get("task_id")))
    dormant(db, make_patient)
    dormant(db, make_patient)
    c = client_for(db, tenant)
    body = {"request_id": str(uuid.uuid4()), "template": {"subject": "Hi {first_name}", "body": "Hello {first_name}"},
            "selection": {"all": True}, "expected_recipients": 2}
    r1, r2 = c.post("/api/bulk-email/send", json=body), c.post("/api/bulk-email/send", json=body)
    assert r1.status_code == r2.status_code == 202, r1.text + r2.text
    assert r1.json()["id"] == r2.json()["id"] and r1.json()["duplicate"] is False and r2.json()["duplicate"] is True
    assert r1.json()["total"] == 2
    assert len(queued) == 2 and len(set(queued)) == 2  # each email is handed to the queue once, not once per click


# ---------- unsubscribe ----------

def test_every_email_has_a_working_unsubscribe_link(db, tenant, make_patient, mail):
    p = dormant(db, make_patient)
    c, _ = run(db, tenant)
    deliver(db, c)
    m = mail.calls[0]
    token = outreach.unsubscribe.make_token(tenant.id, p.id)
    assert f"/unsubscribe/{token}" in m["body"]
    assert m["headers"]["List-Unsubscribe"] == f"<{outreach.unsubscribe.links(token)['post']}>"
    assert m["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"

    web = client_for(db, tenant, signed_in=False)
    assert web.get(f"/api/unsubscribe/{token}").json()["clinic"] == "Test Clinic"
    db.refresh(p)
    assert p.email_opt_in is True  # opening the link (a mail scanner does) changes nothing
    assert web.post(f"/api/unsubscribe/{token}", content="List-Unsubscribe=One-Click").status_code == 200  # the button / one click
    db.refresh(p)
    assert p.email_opt_in is False and p.email_opted_out_at is not None
    assert web.post(f"/api/unsubscribe/{token}").status_code == 200  # safe to repeat


def test_a_forged_or_changed_link_does_nothing(db, tenant, make_patient):
    p = dormant(db, make_patient)
    web = client_for(db, tenant, signed_in=False)
    token = outreach.unsubscribe.make_token(tenant.id, p.id)
    for bad in (token[:-2] + "xx", "garbage", token.split(".")[0], "a.b"):
        assert web.get(f"/api/unsubscribe/{bad}").status_code == 404
        assert web.post(f"/api/unsubscribe/{bad}").status_code == 404
    db.refresh(p)
    assert p.email_opt_in is True


def test_the_test_link_never_unsubscribes_anyone(db, tenant, make_patient):
    p = dormant(db, make_patient)
    web = client_for(db, tenant, signed_in=False)
    assert web.post("/api/unsubscribe/test").json()["test"] is True
    db.refresh(p)
    assert p.email_opt_in is True


def test_unsubscribed_patient_is_blocked_at_send_time_and_left_out_next_time(db, tenant, make_patient, mail):
    p = dormant(db, make_patient)
    c, _ = run(db, tenant)
    patients.mark_email_opted_out(db, p.id)  # they unsubscribed after the campaign was queued
    assert deliver(db, c) == ["blocked:no_email_consent"]
    assert mail.calls == []
    db.refresh(p)
    assert csvc.classify(db, tenant, [p], NOON)[p.id] == "unsubscribed"


# ---------- quiet hours and batches ----------

def test_quiet_hours_hold_the_email_instead_of_failing_it(db, tenant, make_patient, mail):
    dormant(db, make_patient)
    c, _ = run(db, tenant)
    [card] = list(db.scalars(select(actions.Action).where(actions.Action.campaign_id == c.id)))
    assert outreach.send_action(db, card.id, NIGHT) == "rescheduled"
    db.refresh(card)
    assert card.status == "approved" and mail.calls == []
    row = db.scalar(select(actions.Outbox).where(actions.Outbox.action_id == card.id))
    assert row.status == "pending" and row.run_at > NIGHT
    local = row.run_at.astimezone(__import__("zoneinfo").ZoneInfo(tenant.timezone))
    assert local.hour == 9  # the next morning
    assert outreach.send_action(db, card.id, row.run_at + timedelta(minutes=1)) == "sent"


def test_batches_are_spaced_and_wait_out_quiet_hours(tenant, monkeypatch):
    monkeypatch.setattr(get_settings(), "bulk_email_batch_size", 2)
    monkeypatch.setattr(get_settings(), "bulk_email_batch_seconds", 60)
    times = csvc._schedule(tenant, 5, NOON)
    assert [int((t - NOON).total_seconds()) for t in times] == [0, 0, 60, 60, 120]
    at_night = csvc._schedule(tenant, 3, NIGHT)  # 01:00 local: everything starts at 09:00 local
    assert at_night[0] == at_night[1] and at_night[0].astimezone(__import__("zoneinfo").ZoneInfo(tenant.timezone)).hour == 9
    assert (at_night[2] - at_night[0]).total_seconds() == 60


def test_defaults_are_50_per_minute_and_2000_at_most():
    s = get_settings()
    assert (s.bulk_email_batch_size, s.bulk_email_batch_seconds, s.bulk_email_max_recipients) == (50, 60, 2000)


# ---------- sent, failed, blocked; Contacted ----------

def test_status_counts_and_sent_patients_move_to_contacted(db, tenant, make_patient, mail):
    ok = dormant(db, make_patient)
    revoked = dormant(db, make_patient)
    broken = dormant(db, make_patient)
    c, _ = run(db, tenant)
    revoked.email_opt_in = False
    results = {}
    for card in db.scalars(select(actions.Action).where(actions.Action.campaign_id == c.id)):
        mail.fail = "SendGrid 400" if card.patient_id == broken.id else None
        results[card.patient_id] = outreach.send_action(db, card.id, NOON)
    assert results[ok.id] == "sent" and results[revoked.id].startswith("blocked") and results[broken.id] == "failed"
    st = csvc.status(db, tenant, c.id)
    assert (st["sent"], st["failed"], st["blocked"], st["waiting"], st["finished"]) == (1, 1, 1, 0, True)
    assert st["blocked_reasons"] == {"no_email_consent": 1}

    assert ok.id in actions.contacted_since(db, tenant.id, NOON - timedelta(days=14)) or ok.id in actions.contacted_since(
        db, tenant.id, datetime.now(timezone.utc) - timedelta(days=14))
    web = client_for(db, tenant)
    contacted = web.get("/api/today?view=contacted").json()
    assert [x["patient"]["id"] for x in contacted["cards"]] == [str(ok.id)]


def test_emailed_patients_come_off_the_today_list(db, tenant, make_patient):
    p = dormant(db, make_patient)
    card = actions.create_action(db, p, "outreach", score=60, cooldown_days=0)
    card.status = "awaiting_approval"
    run(db, tenant)
    db.refresh(card)
    assert card.status == "withdrawn"


# ---------- test email ----------

def test_send_test_goes_only_to_the_signed_in_user(db, tenant, make_patient, mail):
    p = dormant(db, make_patient, first_name="Ana")
    web = client_for(db, tenant)
    r = web.post("/api/bulk-email/test", json={"template": {"subject": "Hi {first_name}", "body": "Hello {first_name}"},
                                                "selection": {"all": True}})
    assert r.status_code == 200, r.text
    [m] = mail.calls
    owner = list_users(db, tenant.id)[0].email
    assert m["to"] == owner and m["to"] != p.email
    assert m["subject"] == "[TEST] Hi Ana"
    assert "/unsubscribe/test" in m["body"]
    assert db.scalar(select(outreach.Message)) is None  # no patient message was created
    assert db.scalar(select(actions.Action).where(actions.Action.kind == "bulk_email")) is None


def test_preview_uses_a_real_patient_and_reports_counts(db, tenant, make_patient):
    dormant(db, make_patient, first_name="Ana")
    dormant(db, make_patient, email_opt_in=False)
    web = client_for(db, tenant)
    r = web.post("/api/bulk-email/preview", json={"template": {"subject": "Hi {first_name}", "body": "Hello {first_name}"},
                                                   "selection": {"all": True}}).json()
    assert r["recipients"] == 1 and r["excluded"] == {"no_consent": 1} and r["errors"] == []
    assert r["sample"]["subject"] == "Hi Ana" and "{" not in r["sample"]["text"]
    bad = web.post("/api/bulk-email/preview", json={"template": {"subject": "Hi {nope}", "body": "x"},
                                                     "selection": {"all": True}}).json()
    assert bad["errors"] and "{nope}" in bad["errors"][0]


def test_demo_mode_sends_only_to_the_demo_contact(db, tenant, make_patient, mail):
    p = dormant(db, make_patient)
    tenant.settings = {"demo_mode": True, "demo_email": "me@example.com"}
    c, _ = run(db, tenant)
    deliver(db, c, NIGHT)  # demo mode ignores quiet hours, and never reaches the patient
    assert [m["to"] for m in mail.calls] == ["me@example.com"] and mail.calls[0]["to"] != p.email
    assert mail.calls[0]["subject"].startswith("[Demo")


def test_only_owners_can_use_bulk_email(db, tenant):
    web = client_for(db, tenant, role="staff")
    assert web.get("/api/bulk-email/dormant").status_code == 403
    assert web.post("/api/bulk-email/send", json={"request_id": str(uuid.uuid4()), "template": {}, "selection": {}}).status_code == 403


def client_for(db, tenant, role="owner", signed_in=True):
    owner = list_users(db, tenant.id)[0]
    principal = Principal(owner.id, tenant.id, role, owner.email)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    if signed_in:
        app.dependency_overrides[current_principal] = lambda: principal
    return TestClient(app)
