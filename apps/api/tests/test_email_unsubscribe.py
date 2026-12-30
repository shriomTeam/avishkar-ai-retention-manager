"""A patient who unsubscribed from email stays unsubscribed: no import or sync can opt them in again."""

from app.modules import outreach, patients, sync
from app.modules.outreach import Message

CSV = ("Guest Id,First Name,Last Name,Email,Mobile Number,Receive Marketing Email\n"
       "G1,Ana,Test,ana@example.com,+16025551234,Yes\n").encode()


def test_unsubscribe_records_when_and_blocks_a_later_sync(db, tenant, make_patient):
    p = make_patient(email_opt_in=True)
    assert p.email_opted_out_at is None
    patients.mark_email_opted_out(db, p.id)
    db.refresh(p)
    assert p.email_opt_in is False and p.email_opted_out_at is not None

    again = patients.upsert_patient(db, tenant.id, p.source, p.external_id, email_opt_in=True)  # the PMS still says yes
    assert again.email_opt_in is False and again.email_opted_out_at is not None


def test_csv_import_cannot_opt_back_in_someone_who_unsubscribed(db, tenant):
    sync.ingest_csv(db, tenant.id, "csv", "client", CSV, timezone_name="UTC")
    p = patients.find_patient_by_external(db, tenant.id, "csv", "G1")
    assert p.email_opt_in is True

    patients.mark_email_opted_out(db, p.id)
    sync.ingest_csv(db, tenant.id, "csv", "client", CSV, timezone_name="UTC")  # the same export, uploaded again
    db.refresh(p)
    assert p.email_opt_in is False and p.email_opted_out_at is not None


def test_sendgrid_unsubscribe_event_keeps_the_patient_out(db, tenant, make_patient):
    p = make_patient(email_opt_in=True)
    db.add(Message(tenant_id=tenant.id, patient_id=p.id, channel="email", direction="out", body="Hi", provider="sendgrid",
                   provider_message_id="sg-1", status="sent"))
    db.flush()
    outreach.record_email_unsubscribe(db, "sg-1.filter0001")
    db.refresh(p)
    assert p.email_opt_in is False and p.email_opted_out_at is not None
    assert patients.upsert_patient(db, tenant.id, p.source, p.external_id, email_opt_in=True).email_opt_in is False


def test_sendgrid_receipt_finds_its_message(db, tenant, make_patient):
    from fastapi.testclient import TestClient

    from app.core.db import get_db
    from app.main import create_app

    m = Message(tenant_id=tenant.id, patient_id=make_patient().id, channel="email", direction="out", body="Hi", provider="sendgrid",
                provider_message_id="sg-2", status="sent")
    db.add(m)
    db.flush()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    assert TestClient(app).post("/webhooks/sendgrid/events", json=[{"sg_message_id": "sg-2.filter0001", "event": "delivered"}]).status_code == 204
    assert m.status == "delivered"


def test_only_the_patient_can_opt_back_in(db, tenant, make_patient):
    p = make_patient(email_opt_in=True)
    patients.mark_email_opted_out(db, p.id)
    patients.mark_email_opted_in(db, p.id)
    db.refresh(p)
    assert p.email_opt_in is True and p.email_opted_out_at is None
    assert patients.upsert_patient(db, tenant.id, p.source, p.external_id, email_opt_in=True).email_opt_in is True
