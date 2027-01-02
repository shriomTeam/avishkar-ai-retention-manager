"""Orders of events that went wrong: webhooks ahead of our own requests, and a row held by someone else."""
# ruff: noqa: F811 (pytest fixtures shared with the other WhatsApp tests)

import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.security import encrypt_secret
from app.modules import outreach, tenancy, whatsapp_send
from app.modules.outreach import Message
from app.modules.whatsapp_connect import coexistence as coex
from app.modules.whatsapp_connect import meta
from app.modules.whatsapp_connect.meta import MetaError, MockClient
from app.modules.whatsapp_connect.models import WhatsAppAccount, WhatsAppWebhookSeen
from tests.test_whatsapp import PHONE, client  # noqa: F401
from tests.test_whatsapp_coexistence import PRIVATE, SYNCS, _echo, _join, _row, _states, offered  # noqa: F401
from tests.test_whatsapp_connect import _event, _post, client_for, mock_mode, owner  # noqa: F401
from tests.test_whatsapp_meta import _hook, app_saved, graph, on_meta  # noqa: F401

OLD = "mock-token:mock-coex"


def _refuse_old_token(spy):
    def wabas_of_token(token):
        if token == OLD:
            raise MetaError("invalid_token")
        return MockClient.wabas_of_token(spy, token)

    spy.wabas_of_token = wabas_of_token


def _lose(db, error="invalid_token"):
    row = _row(db)
    row.status, row.last_error = "needs_reconnect", error
    db.commit()


# ---------- 1. Meta's "reconnected" is here before the sign-in ----------


@pytest.mark.parametrize("gone", ["PARTNER_REMOVED", "ACCOUNT_OFFBOARDED"])
def test_reconnected_before_the_sign_in_does_not_block_it(db, owner, offered, gone):
    _join(owner)
    coex.run_syncs(db)
    _post(owner, _event(event=gone))
    _post(owner, _event(event="ACCOUNT_RECONNECTED"))
    assert owner.get("/api/whatsapp/connect").json()["state"] == "connected"
    v = _join(owner)
    assert v["state"] == "connected" and v["sync"]["contacts"] == "pending"
    assert coex.run_syncs(db) == 2


# ---------- 2. which sign-in is a new onboarding ----------


def test_a_token_meta_refuses_before_its_time_means_a_new_onboarding(db, owner, offered):
    _join(owner)
    coex.run_syncs(db)
    _refuse_old_token(offered)
    _lose(db)
    _join(owner, code="mock-coex-again")
    assert _states(db) == ("pending", "pending") and coex.run_syncs(db) == 2


def test_an_end_meta_told_us_of_counts_whatever_the_last_error_says(db, owner, offered):
    _join(owner)
    coex.run_syncs(db)
    _post(owner, _event())  # PARTNER_REMOVED
    _lose(db)  # a later check found the token refused, and wrote that over it
    _join(owner)
    assert coex.run_syncs(db) == 2


@pytest.mark.parametrize("ran_out", [False, True])
def test_a_plain_renewal_does_not_send_the_syncs_again(db, owner, offered, ran_out):
    _join(owner)
    coex.run_syncs(db)
    row = _row(db)
    row.token_expires_at = datetime.now(timezone.utc) + timedelta(days=-1 if ran_out else 3)
    db.commit()
    if ran_out:  # the token ended on the date Meta had given: nothing else happened
        _refuse_old_token(offered)
        _lose(db)
    _join(owner, code="mock-coex-again")
    assert coex.run_syncs(db) == 0 and offered.calls == SYNCS


# ---------- 3 and 4, with two connections to the database ----------


@pytest.fixture
def committed(engine):
    """A clinic with a coexistence number that other connections can see. Removed afterwards."""
    with Session(engine, expire_on_commit=False) as s:
        t = tenancy.Tenant(name="Locks", location="", timezone="UTC", settings={})
        s.add(t)
        s.flush()
        n = str(uuid.uuid4().int)[:12]
        a = WhatsAppAccount(tenant_id=t.id, waba_id=f"mock-{n}", phone_number_id=f"p{n}", status="connected",
                            coexistence=True, token_enc=encrypt_secret("mock-token:mock-coex"),
                            webhook_subscribed_at=datetime.now(timezone.utc))
        coex.start(a)
        s.add(a)
        s.commit()
    yield t, a
    with Session(engine) as s:
        s.execute(delete(Message).where(Message.tenant_id == t.id))
        s.execute(delete(WhatsAppAccount).where(WhatsAppAccount.tenant_id == t.id))
        s.execute(delete(tenancy.Tenant).where(tenancy.Tenant.id == t.id))
        s.execute(delete(WhatsAppWebhookSeen))  # the fingerprint a deletion leaves
        s.commit()


def test_the_result_of_a_sync_waits_for_the_row(engine, committed, mock_mode):
    _, account = committed
    other = Session(engine)
    release = threading.Timer(0.5, other.commit)

    class HeldMeanwhile(MockClient):
        def request_sync(self, token, phone_number_id, sync_type):
            other.scalar(select(WhatsAppAccount).where(WhatsAppAccount.id == account.id).with_for_update())
            release.start()

    meta.set_client(HeldMeanwhile())
    try:
        with Session(engine) as s:
            coex._sync(s, account.id, "contacts", "smb_app_state_sync")
    finally:
        release.join()
        other.close()
    with Session(engine) as s:
        assert s.get(WhatsAppAccount, account.id).contacts_sync_state == "requested"


# ---------- 4. the deletion is here before the message ----------


def test_a_deletion_that_comes_first_still_counts(client, db, on_meta, make_patient):
    p = make_patient(phone=PHONE)
    _hook(client, "smb_message_echoes", _echo(id="wamid.r9", type="revoke", revoke={"original_message_id": "wamid.e9"}))
    _hook(client, "smb_message_echoes", _echo(id="wamid.e9", type="text", text={"body": PRIVATE}))
    assert [m.body for m in db.scalars(select(Message).where(Message.patient_id == p.id))] == [
        outreach.service.DELETED_ON_PHONE]


def test_a_deletion_handled_at_the_same_time_as_its_message(engine, committed, monkeypatch):
    tenant, account = committed
    monkeypatch.setattr(outreach.service.patients, "find_patient_by_phone", lambda *a: None)
    seen = []
    echo = whatsapp_send.Event("phone_message", account.phone_number_id, account.waba_id, PHONE, "wamid.same", PRIVATE)
    revoke = whatsapp_send.Event("phone_revoke", account.phone_number_id, account.waba_id, message_id="wamid.same")

    def delete_it():
        with Session(engine) as s:
            outreach.record_whatsapp_event(s, revoke, "meta")
            seen.append("deleted")
            s.commit()

    with Session(engine) as first:
        outreach.service.hold_message_id(first, tenant.id, echo.message_id)  # as the echo does before it saves
        second = threading.Thread(target=delete_it)
        second.start()
        second.join(0.5)
        assert seen == []  # the deletion waits until the message is saved
        first.commit()
    second.join(5)
    assert seen == ["deleted"]
