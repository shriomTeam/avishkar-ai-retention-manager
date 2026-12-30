"""Safety rules for sending: consent, frequency, duplicates, quiet hours, STOP."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.modules import actions, outreach, patients, templates
from app.modules.actions.service import approve
from app.modules.outreach import Message

# 17:00 UTC = 10:00 in Phoenix (UTC-7, no DST): inside the sending window.
NOON = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)
NIGHT = datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc)  # 01:00 in Phoenix


@pytest.fixture
def approved_action(db, tenant, make_patient):
    def _make(channel="sms", **patient_kw):
        p = make_patient(**patient_kw)
        a = actions.create_action(db, p, "reactivation", channel=channel, source="manual")
        actions.apply_draft(db, a, action_text="x", body=None, subject=None, call_script=None,
                            sentiment="neutral", channel=None, model="t", fallback=False)
        approve(db, tenant.id, a.id, "staff@example.com", body="Hi Ana, we miss you.")  # typed by staff
        return a, p

    return _make


def count_msgs(db, patient):
    return db.scalar(select(func.count()).select_from(Message).where(Message.patient_id == patient.id))


def test_sends_once_and_adds_stop_footer(db, approved_action):
    a, p = approved_action()
    assert outreach.send_action(db, a.id, NOON) == "sent"
    msg = db.scalar(select(Message).where(Message.patient_id == p.id))
    assert msg.body.endswith("Reply STOP to opt out.") and a.status == "sent"


def test_duplicate_task_does_not_send_twice(db, approved_action):
    a, p = approved_action()
    outreach.send_action(db, a.id, NOON)
    assert outreach.send_action(db, a.id, NOON) == "noop"
    assert count_msgs(db, p) == 1


def test_blocks_without_sms_consent(db, approved_action):
    a, p = approved_action(sms_opt_in=False)
    assert outreach.send_action(db, a.id, NOON) == "blocked:no_sms_consent"
    assert a.status == "blocked" and count_msgs(db, p) == 0


def test_consent_withdrawn_after_approval_is_respected(db, approved_action):
    a, p = approved_action()
    patients.mark_sms_opted_out(db, p.id)
    db.refresh(p)
    assert outreach.send_action(db, a.id, NOON).startswith("blocked")


def test_frequency_limit(db, tenant, approved_action):
    a1, p = approved_action()
    outreach.send_action(db, a1.id, NOON)
    a2 = actions.create_action(db, p, "recall", channel="sms", source="manual")
    actions.apply_draft(db, a2, action_text="x", body=None, subject=None, call_script=None,
                        sentiment=None, channel=None, model="t", fallback=False)
    approve(db, tenant.id, a2.id, "staff@example.com", body="Second message")
    assert outreach.send_action(db, a2.id, NOON) == "blocked:frequency_limit"


def _card_on(db, tenant, p, channels, kind="outreach"):
    """A card sent on these channels at once. Returns its actions, not handed to the provider yet."""
    a = actions.create_action(db, p, kind, priority=85, score=85, context="Away 200 days", channel="sms")
    templates.write_action(db, a.id)
    actions.set_channels(db, tenant.id, a.id, channels, "staff@example.com")
    actions.send_card(db, tenant.id, a.id, "staff@example.com")
    return list(db.scalars(select(actions.Action).where(
        actions.Action.patient_id == p.id, actions.Action.kind == kind, actions.Action.status == "approved")))


def test_messages_of_one_card_count_as_one_contact(db, tenant, make_patient):
    """The limit is 1 here: the email still follows the text, and the next card is stopped."""
    p = make_patient()
    both = _card_on(db, tenant, p, ["sms", "email"])
    assert {a.channel for a in both} == {"sms", "email"} and len({a.send_id for a in both}) == 1
    assert [outreach.send_action(db, a.id, NOON) for a in both] == ["sent", "sent"]
    assert count_msgs(db, p) == 2
    later = _card_on(db, tenant, p, ["sms", "email"], kind="recall")
    assert [outreach.send_action(db, a.id, NOON) for a in later] == ["blocked:frequency_limit"] * 2
    assert count_msgs(db, p) == 2


def test_a_card_on_two_channels_uses_one_of_two_allowed_contacts(db, tenant, make_patient):
    tenant.settings = {**(tenant.settings or {}), "max_messages_per_patient_per_7d": 2}
    db.flush()
    p = make_patient()
    for a in _card_on(db, tenant, p, ["sms", "email"]):
        outreach.send_action(db, a.id, NOON)
    assert outreach.messaged_recently(db, tenant, [p.id], NOON) == set()  # two messages, one contact
    second = _card_on(db, tenant, p, ["sms", "email"], kind="recall")
    assert [outreach.send_action(db, a.id, NOON) for a in second] == ["sent", "sent"]
    assert outreach.messaged_recently(db, tenant, [p.id], NOON) == {p.id}
    third = actions.create_action(db, p, "reactivation", channel="sms", source="manual")
    third.status = "awaiting_approval"
    approve(db, tenant.id, third.id, "staff@example.com", body="Hi Ana, we miss you.")
    assert outreach.send_action(db, third.id, NOON) == "blocked:frequency_limit"


def test_approving_the_same_card_again_is_a_new_contact(db, tenant, make_patient):
    """The text went out, the email came back to staff. Sending it again later is a second contact."""
    p = make_patient()
    by = {a.channel: a for a in _card_on(db, tenant, p, ["sms", "email"])}
    assert outreach.send_action(db, by["sms"].id, NOON) == "sent"
    by["email"].status = "awaiting_approval"
    approve(db, tenant.id, by["email"].id, "staff@example.com")
    assert outreach.send_action(db, by["email"].id, NOON) == "blocked:frequency_limit"


def _out(db, p, action_id=None, days_ago=0, direction="out"):
    db.add(Message(tenant_id=p.tenant_id, patient_id=p.id, action_id=action_id, channel="sms", direction=direction, body="x",
                   provider="mock", status="sent" if direction == "out" else "received",
                   created_at=NOON - timedelta(days=days_ago)))
    db.flush()


def _limited(db, tenant, p):
    blocked = outreach.check_eligibility(db, tenant, p, "sms", NOON) == "frequency_limit"
    assert blocked == (p.id in outreach.messaged_recently(db, tenant, [p.id], NOON))  # campaigns see the same limit
    return blocked


def test_answers_to_a_patient_do_not_use_up_the_limit(db, tenant, make_patient):
    p = make_patient()
    _out(db, p, days_ago=3, direction="in")
    reply = actions.create_action(db, p, "reply", channel="sms", source="reply")
    _out(db, p, reply.id, days_ago=3)  # the AI's reply, approved by staff or sent by itself
    _out(db, p, days_ago=3)  # the HELP text
    _out(db, p, actions.record_staff_message(db, p, "See you soon", "s@x.com").id, days_ago=1)
    assert not _limited(db, tenant, p)
    card = actions.create_action(db, p, "recall", channel="sms", source="manual")
    _out(db, p, card.id)
    assert _limited(db, tenant, p)  # a card still counts


@pytest.mark.parametrize("wrote_days_ago", [None, 10, 0])
def test_staff_writing_first_is_a_contact(db, tenant, make_patient, wrote_days_ago):
    """The patient never wrote, wrote long before, or wrote only after the text."""
    p = make_patient()
    if wrote_days_ago is not None:
        _out(db, p, days_ago=wrote_days_ago, direction="in")
    _out(db, p, actions.record_staff_message(db, p, "We have an offer", "s@x.com").id, days_ago=1)
    assert _limited(db, tenant, p)


def test_a_retry_after_a_provider_outage_is_not_stopped_by_its_own_message(db, approved_action, monkeypatch):
    a, p = approved_action()
    real = outreach.service.get_sms_provider

    class Down:
        name = "mock"

        def send(self, *args, **kw):
            raise outreach.service.ProviderError("timeout", permanent=False)

    monkeypatch.setattr(outreach.service, "get_sms_provider", Down)
    with pytest.raises(outreach.service.ProviderError):
        outreach.send_action(db, a.id, NOON)
    monkeypatch.setattr(outreach.service, "get_sms_provider", real)
    assert outreach.send_action(db, a.id, NOON) == "sent"
    assert count_msgs(db, p) == 1


def test_quiet_hours_reschedule_instead_of_sending(db, approved_action):
    a, p = approved_action()
    assert outreach.send_action(db, a.id, NIGHT) == "rescheduled"
    assert a.status == "approved" and count_msgs(db, p) == 0
    row = db.scalar(select(actions.Outbox).where(actions.Outbox.action_id == a.id))
    assert row.status == "pending" and row.run_at.hour == 16  # 09:00 Phoenix = 16:00 UTC


def test_email_needs_email_consent(db, approved_action):
    a, p = approved_action(channel="email", email_opt_in=False)
    assert outreach.send_action(db, a.id, NOON) == "blocked:no_email_consent"


def test_stop_reply_opts_out_and_is_recorded(db, tenant, approved_action):
    a, p = approved_action()
    outreach.send_action(db, a.id, NOON)
    assert outreach.record_inbound_sms(db, tenant.sms_from_number, p.phone, "STOP", "SM-in-1") == "opted_out"
    db.refresh(p)
    assert p.sms_opt_in is False and p.sms_opted_out_at is not None
    # The same webhook delivered twice is ignored.
    assert outreach.record_inbound_sms(db, tenant.sms_from_number, p.phone, "STOP", "SM-in-1") == "duplicate"


def test_pms_sync_cannot_reopt_in_a_patient_who_said_stop(db, tenant, approved_action):
    a, p = approved_action()
    patients.mark_sms_opted_out(db, p.id)
    db.refresh(p)
    p2 = patients.upsert_patient(db, tenant.id, p.source, p.external_id, sms_opt_in=True)
    assert p2.sms_opt_in is False


def test_open_action_is_unique_per_patient_and_kind(db, make_patient):
    p = make_patient()
    assert actions.create_action(db, p, "reactivation", source="manual") is not None
    assert actions.create_action(db, p, "reactivation", source="manual") is None
