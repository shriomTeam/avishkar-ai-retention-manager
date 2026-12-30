"""WhatsApp cost: priced on delivery from the clinic's rates, unpriced without one, and never shown as zero."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_db
from app.core.security import Principal, current_principal
from app.main import create_app
from app.modules import outreach, whatsapp
from app.modules.outreach import Message
from app.modules.whatsapp import service

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _client(db, tenant, role="owner"):
    from app.modules.tenancy import list_users

    owner = list_users(db, tenant.id)[0]
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_principal] = lambda: Principal(owner.id, tenant.id, role, owner.email)
    return TestClient(app)


@pytest.fixture
def paris(db, tenant):
    tenant.timezone = "Europe/Paris"
    db.flush()
    return tenant


def _message(db, p, pid, category="marketing", channel="whatsapp"):
    m = Message(tenant_id=p.tenant_id, patient_id=p.id, channel=channel, direction="out", body="x", provider="spy",
                provider_message_id=pid, status="sent", wa_category=category)
    db.add(m)
    db.flush()
    return m


def _rate(db, tenant, price, category="marketing", country="FR", currency="EUR"):
    return whatsapp.set_rate(db, tenant.id, country, category, currency, Decimal(price))


def test_no_messages_means_not_connected_not_zero(db, paris):
    r = service.report(db, paris.id, "2026-12", NOW)
    assert r == {"month": "2026-12", "connected": False, "days": [], "total": None}
    _rate(db, paris, "0.1")  # a rate alone connects nothing
    assert service.report(db, paris.id, "2026-12", NOW)["connected"] is False


def test_priced_on_delivery_and_the_rate_is_kept(db, paris, make_patient):
    p = make_patient(phone="+33639980001")
    _rate(db, paris, "0.10")
    m = _message(db, p, "w1")
    assert m.wa_cost is None  # sent is not delivered
    outreach.update_delivery(db, "w1", "delivered")
    assert (m.wa_country, m.wa_rate, m.wa_cost, m.wa_currency) == ("FR", Decimal("0.10"), Decimal("0.10"), "EUR")
    _rate(db, paris, "0.50")  # a new price does not rewrite what was already delivered
    outreach.update_delivery(db, "w1", "delivered")
    assert m.wa_cost == Decimal("0.10")


@pytest.mark.parametrize("phone,category", [
    ("+33639980001", "utility"),    # no rate for the category
    ("+33639980001", None),         # category unknown
    ("+16025550100", "marketing"),  # +1 covers several countries: not guessed
    (None, "marketing"),
])
def test_without_a_rate_a_message_is_unpriced(db, paris, make_patient, phone, category):
    _rate(db, paris, "0.10")
    _rate(db, paris, "0.02", country="US", currency="USD")
    _message(db, make_patient(phone=phone), "w1", category=category)
    outreach.update_delivery(db, "w1", "delivered")
    total = service.report(db, paris.id, None, datetime.now(timezone.utc))["total"]
    assert total == {"messages": 1, "unpriced": 1, "costs": {}}


def test_per_day_in_clinic_time_and_month_total(db, paris, make_patient):
    p = make_patient(phone="+33639980001")
    _rate(db, paris, "0.10")
    when = [datetime(2026, 11, 30, 23, 30, tzinfo=timezone.utc),  # already 1 December in Paris
            datetime(2026, 12, 1, 9, tzinfo=timezone.utc), datetime(2026, 12, 2, 9, tzinfo=timezone.utc),
            datetime(2026, 11, 30, 9, tzinfo=timezone.utc)]
    for i, at in enumerate(when):
        whatsapp.price_delivered(db, _message(db, p, f"w{i}", category="utility" if i == 2 else "marketing"), at)
    _message(db, p, "sms1", channel="sms")
    outreach.update_delivery(db, "sms1", "delivered")

    r = service.report(db, paris.id, "2026-12", NOW)
    assert [(d["date"], d["messages"], d["costs"], d["unpriced"]) for d in r["days"]] == [
        ("2026-12-01", 2, {"EUR": 0.2}, 0), ("2026-12-02", 1, {}, 1)]
    assert r["total"] == {"messages": 3, "unpriced": 1, "costs": {"EUR": 0.2}}


def test_rates_are_for_owners(db, paris):
    body = {"country": "fr", "category": "marketing", "currency": "EUR", "price": "0.1"}
    assert _client(db, paris, "staff").put("/api/whatsapp/rates", json=body).status_code == 403
    owner = _client(db, paris)
    saved = owner.put("/api/whatsapp/rates", json=body).json()
    assert saved["country"] == "FR" and len(owner.get("/api/whatsapp/rates").json()) == 1
    assert owner.put("/api/whatsapp/rates", json={**body, "price": "-1"}).status_code == 422
    assert owner.delete(f"/api/whatsapp/rates/{saved['id']}").status_code == 200
    assert owner.get("/api/whatsapp/rates").json() == []
