"""A campaign by WhatsApp: only a win-back message Meta approved, only for patients who may get it, through the same
send path as a message card. Nothing reaches a real provider."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.main import create_app
from app.modules import actions, outreach, patients, templates
from app.modules.campaigns import service as csvc
from app.modules.templates import MessageTemplate
from app.modules.tenancy import list_users
from tests.test_campaign_channels import NIGHT, NOON, Rec, dormant, senders  # noqa: F401
from tests.test_whatsapp import connected, sent  # noqa: F401

ALL = csvc.Selection(all=True)
CANADA = "+14165550101"  # Meta delivers no marketing to US numbers, so the reachable patients have other numbers
WORDS = "Hi {first_name}, it has been a while. {clinic_name} would love to see you again."


def message(db, tenant, body=WORDS, *, purpose="reactivation", level=5, key=None, meta=True):
    t = templates.service.create(db, tenant.id, purpose=purpose, channel="whatsapp", language="en", level=level,
                                 key=key or templates.segments.UNIVERSAL, subject=None, body=body, by="admin@example.com")
    templates.approve(db, tenant.id, t.id, "admin@example.com")
    if meta:
        templates.register_whatsapp(db, tenant.id, t.id)
    return t


def patient(db, make_patient, phone=CANADA, **kw):
    p = dormant(db, make_patient, phone=phone, **kw)
    p.whatsapp_opt_in = True
    db.flush()
    return p


def chosen(t, **kw):
    return csvc.Template(whatsapp_template_id=t.id if t else None, **kw)


def run(db, tenant, t, channels=("whatsapp",), **kw):
    return csvc.create(db, tenant, "owner@example.com", uuid.uuid4(), chosen(t, **kw), ALL, None, list(channels))[0]


def cards(db, campaign):
    return list(db.scalars(select(actions.Action).where(actions.Action.campaign_id == campaign.id)))


def deliver(db, campaign, now=NOON):
    return [outreach.send_action(db, a.id, now) for a in cards(db, campaign)]


def verdicts(db, tenant, t, rows, now=None):
    now = now or datetime.now(timezone.utc)
    return csvc.classify(db, tenant, rows, now, "whatsapp", templates.campaign_fit(db, tenant, t, rows, now))


# ---------- which messages ----------

def test_only_win_back_messages_meta_approved_are_offered(db, connected):  # noqa: F811
    good = message(db, connected)
    not_asked = message(db, connected, "Is it time for a fresh look, {first_name}? The team at {clinic_name} has a spot for you.", meta=False)
    waiting = message(db, connected, "Dear {first_name}, our doors at {clinic_name} are open whenever you are ready.")
    waiting.wa_status = "pending"
    elsewhere = message(db, connected, "We were talking about you at {clinic_name}, {first_name}, and wondered how you are.")
    elsewhere.wa_account = "meta:another-account"
    thanks = message(db, connected, "Hi {first_name}, thank you for your visit to {clinic_name}.", purpose="thanks")
    db.flush()
    ids = {t.id for t in templates.campaign_choices(db, connected)}
    assert good.id in ids and not {not_asked.id, waiting.id, thanks.id} & ids
    assert all(t.purpose == "reactivation" for t in templates.campaign_choices(db, connected))


def test_a_message_that_was_not_offered_cannot_be_sent(db, connected, make_patient):  # noqa: F811
    patient(db, make_patient)
    thanks = message(db, connected, "Hi {first_name}, thank you for your visit to {clinic_name}.", purpose="thanks")
    for bad in (None, thanks, MessageTemplate(id=uuid.uuid4())):
        with pytest.raises(csvc.CampaignError, match=csvc.PICK_MESSAGE):
            run(db, connected, bad)
    assert db.scalar(select(actions.Action.id).where(actions.Action.kind == "bulk_email")) is None


def test_without_a_working_connection_there_is_no_whatsapp(db, connected, make_patient, monkeypatch):  # noqa: F811
    patient(db, make_patient)
    t = message(db, connected)
    assert csvc.dormant_page(db, connected, None, 0, 100)["whatsapp"]["connected"] is True
    for broken in ("needs_reconnect", "not_routed"):
        with monkeypatch.context() as m:
            m.setattr(f"app.modules.whatsapp_send.{broken}", lambda *a: True)
            assert csvc.dormant_page(db, connected, None, 0, 100)["whatsapp"] == {"connected": False, "messages": []}
            for call in (lambda: run(db, connected, t),
                         lambda: csvc.preview(db, connected, chosen(t), ALL, None, ["whatsapp"]),
                         lambda: csvc.dormant_page(db, connected, None, 0, 100, ["whatsapp"], t.id)):
                with pytest.raises(csvc.CampaignError, match="not connected"):
                    call()
    connected.whatsapp_from_number = None
    assert csvc.dormant_page(db, connected, None, 0, 100)["whatsapp"]["connected"] is False


# ---------- who is skipped ----------

def test_consent_phone_stop_and_us_numbers_are_skipped(db, connected, make_patient):  # noqa: F811
    t = message(db, connected)
    ok = patient(db, make_patient)
    said_no = patient(db, make_patient, "+14165550102")
    said_no.whatsapp_opt_in = False
    stopped = patient(db, make_patient, "+14165550103")
    patients.mark_whatsapp(db, stopped.id, opted_in=False)
    listed = patient(db, make_patient, "+14165550104")
    patients.opt_out(db, connected.id, "whatsapp", listed.phone, "reply")
    listed.whatsapp_opted_out_at = None  # on the list only, as after a new import
    no_phone = patient(db, make_patient, None)
    american = patient(db, make_patient, "+16025550105")
    no_offers = patient(db, make_patient, "+14165550106")
    patients.stop_whatsapp_offers(db, no_offers.id, "wa_setting")
    db.flush()
    v = verdicts(db, connected, t, [ok, said_no, stopped, listed, no_phone, american, no_offers])
    assert list(v.values()) == [None, "no_consent", "unsubscribed", "unsubscribed", "no_phone", "us_number", "offers_stopped"]


def test_the_message_must_fit_the_patient(db, connected, make_patient):  # noqa: F811
    p = patient(db, make_patient)
    nameless = patient(db, make_patient, "+14165550102", first_name="")
    general = message(db, connected)
    assert verdicts(db, connected, general, [p, nameless]) == {p.id: None, nameless.id: "missing_details"}
    narrow = message(db, connected, "Ready for your next session, {first_name}? {clinic_name} can find you a time.")
    narrow.level, narrow.segment_key = templates.segments.segment(treatment="facial")
    db.flush()
    assert verdicts(db, connected, narrow, [p]) == {p.id: "other_group"}


def test_a_patient_does_not_get_the_same_message_twice(db, connected, make_patient, sent):  # noqa: F811
    p = patient(db, make_patient)
    t = message(db, connected)
    assert deliver(db, run(db, connected, t)) == ["sent"]
    later = datetime.now(timezone.utc) + timedelta(days=30)
    assert verdicts(db, connected, t, [p], later) == {p.id: "already_received"}


def test_the_screen_counts_the_skipped_and_says_why_per_channel(db, connected, make_patient):  # noqa: F811
    patient(db, make_patient)
    patient(db, make_patient, "+16025550105")
    t = message(db, connected)
    out = csvc.preview(db, connected, chosen(t, subject="Hi", body="Come back {first_name}"), ALL, None, ["email", "whatsapp"])
    assert out["recipients"] == 2 and out["excluded"] == {}  # email reaches both
    assert out["by_channel"]["whatsapp"] == {"recipients": 1, "excluded": {"us_number": 1}}
    assert out["sample"]["whatsapp"]["phone"] == CANADA
    assert "would love to see you" in out["sample"]["whatsapp"]["text"] and "STOP" in out["sample"]["whatsapp"]["text"]
    assert "{" not in out["sample"]["whatsapp"]["text"]
    page = csvc.dormant_page(db, connected, None, 0, 100, ["whatsapp"], t.id)
    assert page["eligible"] == 1 and page["excluded"] == {"us_number": 1}
    assert str(t.id) in {m["id"] for m in page["whatsapp"]["messages"]}


# ---------- sending ----------

def test_the_approved_wording_is_what_goes_out(db, connected, make_patient, sent):  # noqa: F811
    p = patient(db, make_patient, first_name="Bea")
    t = message(db, connected)
    c = run(db, connected, t, sms_body="words nobody approved")
    assert c.channels == "whatsapp" and c.whatsapp_template_id == t.id and c.sms_body is None
    assert deliver(db, c) == ["sent"]
    assert sent[0]["to"] == p.phone and sent[0]["content"][0] == t.wa_sid
    assert sent[0]["body"].startswith("Hi Bea, it has been a while. Test Clinic") and "STOP" in sent[0]["body"]
    assert "nobody approved" not in sent[0]["body"]


def test_a_stop_after_queueing_still_stops_it(db, connected, make_patient, sent):  # noqa: F811
    p = patient(db, make_patient)
    c = run(db, connected, message(db, connected))
    patients.mark_whatsapp(db, p.id, opted_in=False)
    assert deliver(db, c) == ["blocked:no_whatsapp_consent"] and not sent


def test_offers_switched_off_after_queueing_still_stops_it(db, connected, make_patient, sent):  # noqa: F811
    p = patient(db, make_patient)
    c = run(db, connected, message(db, connected))
    patients.stop_whatsapp_offers(db, p.id, "wa_setting")
    assert deliver(db, c) == ["blocked:whatsapp_offers_stopped"] and not sent


def test_quiet_hours_hold_it(db, connected, make_patient, sent):  # noqa: F811
    patient(db, make_patient)
    c = run(db, connected, message(db, connected))
    assert deliver(db, c, NIGHT) == ["rescheduled"] and not sent


def test_demo_mode_sends_to_the_demo_phone_only(db, connected, make_patient, sent):  # noqa: F811
    patient(db, make_patient)
    connected.settings = {**connected.settings, "demo_mode": True, "demo_phone": "+14165559999"}
    db.flush()
    c = run(db, connected, message(db, connected))
    assert deliver(db, c) == ["sent"] and [s["to"] for s in sent] == ["+14165559999"]


def test_a_message_withdrawn_while_waiting_is_not_sent_or_swapped(db, connected, make_patient, sent):  # noqa: F811
    patient(db, make_patient)
    t = message(db, connected)
    c = run(db, connected, t)
    t.wa_status = "paused"
    db.flush()
    assert deliver(db, c) == ["blocked:template_retired"] and not sent
    assert csvc.status(db, connected, c.id)["blocked_reasons"] == {"template_retired": 1}


def test_a_passing_fault_at_meta_holds_it(db, connected, make_patient, sent, monkeypatch):  # noqa: F811
    patient(db, make_patient)
    c = run(db, connected, message(db, connected))
    monkeypatch.setattr("app.modules.whatsapp_send.not_routed", lambda *a: True)
    monkeypatch.setattr("app.modules.whatsapp_send.passing_fault", lambda *a: True)
    assert deliver(db, c) == ["held"] and not sent


def test_the_weekly_limit_counts_one_campaign_once(db, connected, make_patient, senders, sent):  # noqa: F811
    mail, _ = senders
    p = patient(db, make_patient)
    t = message(db, connected)
    c = run(db, connected, t, ("email", "whatsapp"), subject="Hi", body="Come back {first_name}")
    assert sorted(deliver(db, c)) == ["sent", "sent"] and len(mail.calls) == 1 and len(sent) == 1
    assert csvc.classify(db, connected, [p], NOON, "whatsapp")[p.id] == "contacted_recently"


def test_the_api_takes_a_message_id_and_reports_the_skipped(db, connected, make_patient, monkeypatch):  # noqa: F811
    # The local queue waits for the send time in a thread, which at night would keep the test run open until morning.
    monkeypatch.setattr("app.modules.actions.dispatch_outbox", lambda *a: 0)
    patient(db, make_patient)
    t = message(db, connected)
    owner = list_users(db, connected.id)[0]
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: Principal(owner.id, connected.id, "owner", owner.email)
    client = TestClient(app)
    page = client.get(f"/api/bulk-email/dormant?channels=whatsapp&whatsapp_template_id={t.id}")
    assert page.status_code == 200 and page.json()["eligible"] == 1
    r = client.post("/api/bulk-email/send", json={
        "request_id": str(uuid.uuid4()), "template": {"whatsapp_template_id": str(t.id)}, "selection": {"all": True},
        "channels": ["whatsapp"]})
    assert r.status_code == 202 and r.json()["channels"] == ["whatsapp"] and r.json()["recipients"] == 1


# ---------- a receipt that says it failed after all ----------

def test_a_failed_receipt_counts_as_failed_and_not_as_received(db, connected, make_patient, sent):  # noqa: F811
    p = patient(db, make_patient)
    t = message(db, connected)
    c = run(db, connected, t)
    assert deliver(db, c) == ["sent"]
    for _ in range(2):  # Meta repeats receipts
        assert outreach.update_delivery(db, "WA-1", "failed", "Meta 131049")
    now = csvc.status(db, connected, c.id)
    assert (now["sent"], now["failed"], now["failed_reasons"]) == (0, 1, {"Meta 131049": 1})
    assert verdicts(db, connected, t, [p]) == {p.id: None}  # neither "already received" nor "contacted recently"
    assert deliver(db, c) == ["noop"] and len(sent) == 1  # nothing is sent again by itself


def test_a_failed_receipt_that_beats_our_own_answer_counts_too(db, connected, make_patient, monkeypatch):  # noqa: F811
    def send(self, to, from_number, *, body="", content=None, ref=""):
        outreach.update_delivery(db, "WA-early", "failed", "Meta 131049", ref)
        db.commit()  # the receipt is its own request, and saves what it learned
        return "WA-early"

    monkeypatch.setattr("app.modules.whatsapp_send.mock.MockGateway.send", send)
    patient(db, make_patient)
    c = run(db, connected, message(db, connected))
    deliver(db, c)
    now = csvc.status(db, connected, c.id)
    assert (now["sent"], now["failed"]) == (0, 1)


# ---------- Meta's daily limit ----------

def test_more_than_250_whatsapp_recipients_brings_a_warning(db, connected, make_patient):  # noqa: F811
    t = message(db, connected)
    for i in range(250):
        patient(db, make_patient, f"+1416556{i:04d}")
    preview = lambda: csvc.preview(db, connected, chosen(t), ALL, None, ["whatsapp"])  # noqa: E731
    assert preview()["recipients"] == 250 and preview()["whatsapp_over_limit"] is False
    patient(db, make_patient, "+14165570000")
    assert preview()["whatsapp_over_limit"] is True


# ---------- one number, several patients ----------

def test_a_shared_number_gets_one_whatsapp(db, connected, make_patient, sent):  # noqa: F811
    family = [patient(db, make_patient, CANADA, first_name=n) for n in ("Ana", "Ben", "Cleo")]
    alone = patient(db, make_patient, "+14165550102")
    t = message(db, connected)
    out = csvc.preview(db, connected, chosen(t), ALL, None, ["whatsapp"])
    assert out["recipients"] == 2 and out["excluded"] == {"shared_number": 2}
    page = csvc.dormant_page(db, connected, None, 0, 1, ["whatsapp"], t.id)  # a sharer on another page counts too
    rows = [csvc.dormant_page(db, connected, None, i, 1, ["whatsapp"], t.id)["rows"][0] for i in range(page["total"])]
    assert sorted(str(r["excluded"]) for r in rows) == ["None", "None", "shared_number", "shared_number"]
    c = run(db, connected, t)
    assert c.recipients == 2 and deliver(db, c) == ["sent", "sent"]
    assert sorted(s["to"] for s in sent) == [CANADA, alone.phone] and len(family) == 3


def test_a_sharer_who_cannot_get_it_does_not_take_the_place(db, connected, make_patient):  # noqa: F811
    no = patient(db, make_patient, CANADA)
    no.whatsapp_opt_in = False
    yes = patient(db, make_patient, CANADA)
    db.flush()
    assert verdicts(db, connected, message(db, connected), [no, yes]) == {no.id: "no_consent", yes.id: None}
