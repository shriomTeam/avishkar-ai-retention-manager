"""A campaign can go by email, by text message or both: who gets what, per-channel exclusions, one contact not two,
placeholders in the text, quiet hours and the weekly limit. A fake provider records every message."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.modules import actions, outreach
from app.modules.campaigns import service as csvc
from app.modules.outreach.providers import ProviderError

NOON = datetime(2026, 11, 2, 19, 0, tzinfo=timezone.utc)   # 12:00 in Phoenix
NIGHT = datetime(2026, 11, 3, 8, 0, tzinfo=timezone.utc)   # 01:00 in Phoenix


class Rec:
    name = "mock"

    def __init__(self):
        self.calls = []

    def send(self, to, *args, **kw):
        self.calls.append((to, args, kw))
        return f"mock-{len(self.calls)}"


@pytest.fixture
def senders(monkeypatch):
    mail, sms = Rec(), Rec()
    monkeypatch.setattr("app.modules.outreach.service.get_email_provider", lambda: mail)
    monkeypatch.setattr("app.modules.outreach.get_email_provider", lambda: mail)
    monkeypatch.setattr("app.modules.outreach.service.get_sms_provider", lambda: sms)
    return mail, sms


def dormant(db, make_patient, **kw):
    p = make_patient(**kw)
    p.segment, p.visit_count = "dormant", 2
    p.last_visit_at = datetime.now(timezone.utc) - timedelta(days=200)
    p.ltv = Decimal(100)
    db.flush()
    return p


T = csvc.Template(subject="We miss you", body="Hi {first_name}, come back to {clinic_name}.",
                  sms_body="Hi {first_name}, {clinic_name} misses you. Book again?")
ALL = csvc.Selection(all=True)


def run(db, tenant, channels, template=T):
    return csvc.create(db, tenant, "owner@example.com", uuid.uuid4(), template, ALL, None, channels)


def deliver(db, campaign, now=NOON):
    ids = list(db.scalars(select(actions.Action.id).where(actions.Action.campaign_id == campaign.id)))
    return [outreach.send_action(db, i, now) for i in ids]


def test_both_channels_send_one_email_and_one_text_per_patient(db, tenant, make_patient, senders):
    mail, sms = senders
    both = dormant(db, make_patient, first_name="Bea")
    c, created = run(db, tenant, ["email", "sms"])
    assert created and c.recipients == 1 and c.channels == "email,sms"
    assert sorted(deliver(db, c)) == ["sent", "sent"]  # the text and the email of one campaign are not two contacts
    assert len(mail.calls) == 1 and len(sms.calls) == 1
    assert mail.calls[0][0] == both.email and sms.calls[0][0] == both.phone
    text = sms.calls[0][1][0]
    assert text.startswith("Hi Bea, Test Clinic misses you.") and "STOP" in text and "{" not in text


def test_each_patient_gets_only_the_channels_they_agreed_to(db, tenant, make_patient, senders):
    mail, sms = senders
    only_sms = dormant(db, make_patient, email_opt_in=False)
    only_email = dormant(db, make_patient, sms_opt_in=False)
    neither = dormant(db, make_patient, sms_opt_in=False, email_opt_in=False)
    both = dormant(db, make_patient)
    c, _ = run(db, tenant, ["email", "sms"])
    assert c.recipients == 3 and c.excluded == {"no_consent": 1}  # `neither` is the only one nobody can reach
    deliver(db, c)
    assert sorted(x[0] for x in mail.calls) == sorted([only_email.email, both.email])
    assert sorted(x[0] for x in sms.calls) == sorted([only_sms.phone, both.phone])
    assert neither.email not in [x[0] for x in mail.calls]


def test_sms_only_campaign_sends_no_email_and_needs_no_email_setup(db, tenant, make_patient, senders):
    mail, sms = senders
    dormant(db, make_patient)
    dormant(db, make_patient, sms_opt_in=False)
    c, _ = run(db, tenant, ["sms"], csvc.Template(sms_body="Hi {first_name}, we miss you at {clinic_name}."))
    assert c.recipients == 1 and c.channels == "sms"
    deliver(db, c)
    assert len(sms.calls) == 1 and not mail.calls


def test_sms_exclusions_use_sms_consent_phone_and_stop(db, tenant, make_patient):
    now = datetime.now(timezone.utc)
    ok = dormant(db, make_patient)
    no_phone = dormant(db, make_patient, phone=None)
    stopped = dormant(db, make_patient)
    stopped.sms_opted_out_at = now
    no_consent = dormant(db, make_patient, sms_opt_in=False)
    v = csvc.classify(db, tenant, [ok, no_phone, stopped, no_consent], now, "sms")
    assert v == {ok.id: None, no_phone.id: "no_phone", stopped.id: "unsubscribed", no_consent.id: "no_consent"}


def test_text_template_is_checked_before_anything_is_queued(db, tenant, make_patient):
    dormant(db, make_patient)
    for bad, msg in ((csvc.Template(sms_body=""), "The text message is empty"),
                     (csvc.Template(sms_body="Hi {nickname}"), "Unknown placeholder: {nickname}"),
                     (csvc.Template(sms_body="x" * 401), "longer than 400")):
        with pytest.raises(csvc.CampaignError, match=msg):
            run(db, tenant, ["sms"], bad)
    assert db.scalar(select(actions.Action.id).where(actions.Action.kind == "bulk_email")) is None


def test_missing_first_name_gets_a_neutral_text(db, tenant, make_patient, senders):
    _, sms = senders
    dormant(db, make_patient, first_name="")
    c, _ = run(db, tenant, ["sms"], csvc.Template(sms_body="Hi {first_name}, see you soon?"))
    deliver(db, c)
    assert sms.calls[0][1][0].startswith("Hi there, see you soon?")


def test_texts_wait_for_the_morning_and_are_not_failed(db, tenant, make_patient, senders):
    _, sms = senders
    dormant(db, make_patient)
    c, _ = run(db, tenant, ["sms"], csvc.Template(sms_body="Hi {first_name}"))
    assert deliver(db, c, NIGHT) == ["rescheduled"] and not sms.calls


def test_weekly_limit_still_stops_a_patient_who_was_contacted_before(db, tenant, make_patient, senders):
    mail, sms = senders
    p = dormant(db, make_patient)
    c1, _ = run(db, tenant, ["sms"], csvc.Template(sms_body="First {first_name}"))
    deliver(db, c1)
    v = csvc.classify(db, tenant, [p], NOON, "sms")
    assert v[p.id] == "contacted_recently"  # the next campaign leaves them out for the week


def test_double_click_does_not_send_twice_with_two_channels(db, tenant, make_patient, senders):
    mail, sms = senders
    dormant(db, make_patient)
    rid = uuid.uuid4()
    a = csvc.create(db, tenant, "o@example.com", rid, T, ALL, None, ["email", "sms"])
    b = csvc.create(db, tenant, "o@example.com", rid, T, ALL, None, ["email", "sms"])
    assert a[0].id == b[0].id and a[1] and not b[1]
    deliver(db, a[0])
    assert len(mail.calls) == 1 and len(sms.calls) == 1


def test_choosing_no_channel_or_an_unknown_one_is_an_error(db, tenant, make_patient):
    dormant(db, make_patient)
    for bad in ([], ["fax"], ["email", "pigeon"]):
        with pytest.raises(csvc.CampaignError, match="Choose email, text message or WhatsApp"):
            run(db, tenant, bad)


def test_preview_shows_each_channel(db, tenant, make_patient):
    dormant(db, make_patient)
    dormant(db, make_patient, email_opt_in=False)
    out = csvc.preview(db, tenant, T, ALL, None, ["email", "sms"])
    assert out["recipients"] == 2 and out["excluded"] == {}
    assert out["by_channel"]["email"]["recipients"] == 1 and out["by_channel"]["sms"]["recipients"] == 2
    assert out["sample"]["sms"] and out["sample"]["subject"] and "STOP" in out["sample"]["sms"]
    only = csvc.preview(db, tenant, T, ALL, None, ["email"])
    assert only["sample"]["sms"] is None and only["recipients"] == 1


def test_picker_rows_say_which_channels_work_for_each_patient(db, tenant, make_patient):
    dormant(db, make_patient, first_name="Both")
    dormant(db, make_patient, first_name="Mailonly", sms_opt_in=False)
    page = csvc.dormant_page(db, tenant, None, 0, 100, ["email", "sms"])
    can = {r["name"].split()[0]: r["can"] for r in page["rows"]}
    assert can == {"Both": ["email", "sms"], "Mailonly": ["email"]}


def test_failed_text_is_reported_not_hidden(db, tenant, make_patient, monkeypatch):
    class Bad(Rec):
        def send(self, *a, **k):
            raise ProviderError("carrier rejected it", permanent=True)

    monkeypatch.setattr("app.modules.outreach.service.get_sms_provider", lambda: Bad())
    dormant(db, make_patient)
    c, _ = run(db, tenant, ["sms"], csvc.Template(sms_body="Hi {first_name}"))
    assert deliver(db, c) == ["failed"]
    assert csvc.status(db, tenant, c.id)["failed"] == 1
