"""Safety rules for sending: consent, frequency, duplicates, quiet hours, STOP."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from app.modules import actions, outreach, patients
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
