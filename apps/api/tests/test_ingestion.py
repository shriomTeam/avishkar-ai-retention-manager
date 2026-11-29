"""Ingestion layer: platform registry, the three pipes (API poll, webhook, CSV) and the normalizer."""

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import get_db
from app.core.security import Principal, current_principal, encrypt_secret, require_owner
from app.main import create_app
from app.modules import connectors, patients, sync
from app.modules.connectors import (
    AppointmentDTO,
    CenterDTO,
    Connection,
    GuestDTO,
    PackageDTO,
    SaleDTO,
    SaleLineDTO,
    ServiceDTO,
    StaffDTO,
    WebhookAuthError,
)
from app.modules.connectors.zenoti import ZenotiCsvIngestor, ZenotiWebhookReceiver

NOW = datetime(2026, 11, 28, 17, 0, tzinfo=timezone.utc)


# ---------- registry ----------

def test_registry_lists_every_roadmap_platform():
    want = {"boulevard", "mindbody", "zenoti", "pabau", "nextech", "jane", "vagaro", "patientnow", "symplast",
            "mangomint", "aesthetic_record", "aestheticspro", "csv"}
    assert want <= set(connectors.PROVIDERS)
    z = connectors.get_provider("zenoti")
    assert z.built_pipes == ("api", "webhook", "csv") and z.tier == 1
    assert connectors.get_provider("mangomint").pipes == ("webhook", "csv")
    assert not connectors.get_provider("boulevard").supported  # base only, not built yet
    assert connectors.get_provider("csv").built_pipes == ("csv",)


# ---------- Zenoti webhook receiver (pure) ----------

def _env(event_type, data, eid="evt-1"):
    return json.dumps({"id": eid, "event_id": eid, "event_type": event_type,
                       "event_timestamp": "2026-11-28T17:00:00Z", "data": data}).encode()


def test_zenoti_invoice_closed_becomes_a_sale():
    body = _env("Invoice.Closed", {"invoice": {
        "id": "inv1", "invoice_number": 42, "is_closed": True, "invoice_date": "2026-11-28T10:00:00",
        "total_price": {"sum_total": 450.0}, "guest": {"id": "g1"},
        "invoice_items": [{"id": "s1", "name": "Botox", "type": "Service", "price": {"final": 450.0}, "quantity": 1}]}})
    kind, events = ZenotiWebhookReceiver().parse({}, body)
    assert kind == "Invoice.Closed"
    (e,) = events
    assert e.entity == "sale" and isinstance(e.payload, SaleDTO)
    assert e.payload.total == Decimal("450.0") and e.payload.guest_external_id == "g1"
    assert e.payload.lines[0].item_type == "service"


def test_zenoti_guest_and_appointment_group_and_delete():
    r = ZenotiWebhookReceiver()
    _, ev = r.parse({}, _env("Guest.Created", {"id": "g9", "personal_info": {"first_name": "Lia", "last_name": "Ng",
                                                                         "mobile_phone": {"number": "6025550199"}}}))
    assert ev[0].entity == "client" and ev[0].payload.first_name == "Lia"
    _, ev = r.parse({}, _env("AppointmentGroup.Created", {"guest": {"id": "g9"}, "appointments": [
        {"appointment_id": "a1", "start_time_utc": "2026-12-02T16:00:00", "status": 0, "service": {"name": "Filler"}}]}))
    assert ev[0].entity == "appointment" and ev[0].payload.guest_external_id == "g9" and ev[0].payload.status == "booked"
    _, ev = r.parse({}, _env("Guest.Deleted", {"id": "g9"}))
    assert ev[0].op == "delete"
    assert r.parse({}, _env("Class.Booking.Created", {"x": 1}))[1] == []


def test_webhook_signature_is_checked_when_a_secret_is_set():
    body = _env("Guest.Updated", {"id": "g1"})
    r = ZenotiWebhookReceiver("s3cret", "x-zenoti-signature")
    good = hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    r.verify({"X-Zenoti-Signature": good}, body)
    with pytest.raises(WebhookAuthError):
        r.verify({"X-Zenoti-Signature": "nope"}, body)
    ZenotiWebhookReceiver().verify({}, body)  # no secret: the URL token is the trust boundary


# ---------- webhook pipe end to end ----------

@pytest.fixture
def zenoti_conn(db, tenant):
    conn = Connection(tenant_id=tenant.id, provider="zenoti", api_key_enc=encrypt_secret("k" * 20),
                      center_id="c" * 36, center_name="Test", config={}, webhook_token="t" * 43)
    db.add(conn)
    db.flush()
    return conn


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


def test_webhook_endpoint_applies_events_once(client, db, tenant, zenoti_conn):
    url = f"/webhooks/pms/{zenoti_conn.webhook_token}"
    guest = _env("Guest.Created", {"id": "gw1", "personal_info": {"first_name": "Ava", "last_name": "Lo"},
                                   "preferences": {"receive_marketing_sms": True}}, eid="e-guest")
    assert client.post(url, content=guest).json()["status"] == "processed"
    assert client.post(url, content=guest).json()["status"] == "duplicate"  # platform retry

    inv = _env("Invoice.Closed", {"id": "iw1", "invoice_date": (NOW - timedelta(days=3)).isoformat(),
                                  "total_price": {"sum_total": 300}, "guest": {"id": "gw1"}}, eid="e-inv")
    assert client.post(url, content=inv).json()["status"] == "processed"

    p = patients.find_patient_by_external(db, tenant.id, "zenoti", "gw1")
    assert p.first_name == "Ava" and p.sms_opt_in
    assert p.ltv == Decimal("300")  # revenue comes from the invoice
    assert client.post("/webhooks/pms/" + "x" * 43, content=guest).status_code == 404
    rows = list(db.scalars(select(sync.IngestEvent).where(sync.IngestEvent.connection_id == zenoti_conn.id)))
    assert len(rows) == 2 and zenoti_conn.last_webhook_at is not None


def test_webhook_for_unknown_client_makes_a_placeholder(db, tenant, zenoti_conn):
    body = _env("Appointment.Completed", {"appointment": {
        "appointment_id": "ax", "guest": {"id": "new-guest"}, "start_time_utc": "2026-11-20T15:00:00"}}, eid="e-ap")
    assert sync.ingest_webhook(db, zenoti_conn, {}, body)["status"] == "processed"
    p = patients.find_patient_by_external(db, tenant.id, "zenoti", "new-guest")
    assert p is not None and not p.sms_opt_in  # no consent until the real guest record arrives
    assert patients.find_appointment_by_external(db, tenant.id, "zenoti", "ax").status == "closed"


# ---------- CSV pipe ----------

def test_zenoti_csv_rows_map_to_canonical_events():
    ing = ZenotiCsvIngestor("America/Phoenix")
    rows = [{"guestid": "g1", "guestname": "Maya Rao", "email": "m@x.com", "mobilenumber": "(602) 555-0100",
             "smsoptin": "Yes"}, {"guestname": "No Contact"}]
    out = list(ing.parse("client", iter(rows)))
    assert out[0].payload.first_name == "Maya" and out[0].payload.sms_opt_in
    assert isinstance(out[1], str)  # skipped row explained
    (appt,) = ing.parse("appointment", iter([{"guestid": "g1", "appointmentstarttime": "11/20/2026 10:30 AM",
                                              "service": "Botox", "status": "No Show"}]))
    assert appt.payload.status == "no_show"
    assert appt.payload.start_at == datetime(2026, 11, 20, 17, 30, tzinfo=timezone.utc)  # Phoenix is UTC-7


def test_csv_upload_endpoint_imports_clients_appointments_and_sales(client, db, tenant):
    clients_csv = b"Guest ID,First Name,Last Name,Email,Mobile,SMS Opt In\r\ncg1,Rae,Kim,rae@x.com,6025550101,yes\r\n"
    appts_csv = b"Guest ID,Start Time,Service,Therapist,Status,Price\r\ncg1,2026-10-01 10:00,Botox,Dr. P,Closed,$450.00\r\n"
    sales_csv = (b"Invoice No,Guest ID,Sale Date,Item Name,Item Type,Sales(Inc. Tax)\r\n"
                 b"I-1,cg1,2026-10-01,Botox,Service,450\r\nI-1,cg1,2026-10-01,SPF,Product,40\r\n")
    for entity, data in (("client", clients_csv), ("appointment", appts_csv), ("sale", sales_csv)):
        r = client.post("/api/connections/csv/zenoti", data={"entity": entity},
                        files={"file": (f"{entity}.csv", data, "text/csv")})
        assert r.status_code == 200, r.text
        assert r.json()["stats"]["skipped"] == 0
    p = patients.find_patient_by_external(db, tenant.id, "zenoti", "cg1")
    assert p.visit_count == 1 and p.ltv == Decimal("490")  # one invoice, two lines
    assert client.post("/api/connections/csv/zenoti", data={"entity": "inventory"},
                       files={"file": ("x.csv", b"a,b\r\n1,2\r\n", "text/csv")}).status_code == 400


# ---------- API poll pipe ----------

class FakePoller:
    provider = "zenoti"

    def __init__(self):
        self.closed = False

    def list_centers(self):
        return [CenterDTO("c1", "Clinic")]

    def iter_guests(self, center_id, updated_since):
        yield GuestDTO("pg1", "", "", None, None, False, False)

    def get_guest(self, guest_id):
        return GuestDTO(guest_id, "Poll", guest_id, f"{guest_id}@x.com", "6025550111", True, True)

    def iter_appointments(self, center_id, start, end):
        for i in range(3):
            yield AppointmentDTO(f"pa{i}", "pg1", "Botox", "Dr. P", NOW - timedelta(days=30 + 60 * i), None, "closed",
                                 Decimal("100"), None)
        yield AppointmentDTO("pa-other", "pg2", "Filler", None, NOW + timedelta(days=5), None, "booked", None, None)

    def list_packages(self, guest_id, center_id):
        return [PackageDTO(f"pk-{guest_id}", "package", "Laser x6", 2, NOW + timedelta(days=9))]

    def iter_sales(self, center_id, start, end):
        yield SaleDTO("ps1", "pg1", NOW - timedelta(days=30), Decimal("900"), "closed",
                      lines=[SaleLineDTO("Botox", "service", amount=Decimal("900"))])

    def list_staff(self, center_id):
        return [StaffDTO("st1", "Anita", "Patel", "Injector")]

    def list_services(self, center_id):
        return [ServiceDTO("sv1", "Botox", "Injectables", 30, Decimal("450"))]

    def list_inventory(self, center_id, as_of):
        raise RuntimeError("stock endpoint not enabled")  # optional pipe fails softly

    def close(self):
        self.closed = True


def test_poll_sync_fills_all_canonical_tables(db, tenant, zenoti_conn, monkeypatch):
    fake = FakePoller()
    monkeypatch.setattr("app.modules.sync.service.build_poller", lambda conn: fake)
    stats = sync.sync_connection(db, zenoti_conn, NOW)
    assert stats["guests"] == 2  # pg1 from the list, pg2 fetched because an appointment named it
    assert stats["appointments"] == 4 and stats["sales"] == 1 and stats["staff"] == 1 and stats["services"] == 1
    assert stats["packages"] == 2
    assert stats["warnings"] and "inventory" in stats["warnings"][0]
    assert zenoti_conn.status == "active" and fake.closed
    p = patients.find_patient_by_external(db, tenant.id, "zenoti", "pg1")
    assert p.visit_count == 3 and p.ltv == Decimal("900")  # invoice beats appointment list prices
    assert db.scalar(select(patients.StaffMember).where(patients.StaffMember.tenant_id == tenant.id)).first_name == "Anita"


def test_connections_overview_shows_catalog_and_webhook_url(client, zenoti_conn):
    data = client.get("/api/connections").json()
    by_key = {c["key"]: c for c in data["pms"]}
    assert by_key["zenoti"]["connected"] and by_key["zenoti"]["webhook_url"].endswith(zenoti_conn.webhook_token)
    assert by_key["zenoti"]["built_pipes"] == ["api", "webhook", "csv"]
    assert not by_key["mindbody"]["supported"] and by_key["mindbody"]["status_label"] == "Coming soon"
    assert "tier" not in by_key["mindbody"] and "notes" not in by_key["mindbody"]  # internal roadmap data stays server-side
    new = client.post(f"/api/connections/{zenoti_conn.id}/webhook/rotate").json()["webhook_url"]
    assert not new.endswith("t" * 43)


def test_poll_sync_refuses_platform_without_api(client, db, tenant):
    conn = Connection(tenant_id=tenant.id, provider="mangomint", api_key_enc=encrypt_secret(""),
                      center_id="-", config={}, webhook_token=uuid.uuid4().hex * 2)
    db.add(conn)
    db.flush()
    assert client.post(f"/api/sync/{conn.id}").status_code == 400
