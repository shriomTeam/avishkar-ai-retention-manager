"""The figures the hand checklist quotes for the made-up sample clinic."""

from datetime import datetime, timezone

from sqlalchemy import select

from app import sample_reports
from app.modules import erasure
from app.modules.patients import Patient
from app.modules.reports import monthly
from app.modules.whatsapp import service

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)


def test_sample_clinic_figures(db):
    tenant = sample_reports.build(db, NOW, "o@sample-test.example", "s@sample-test.example")
    month = sample_reports.main_month(NOW).strftime("%Y-%m")
    assert month == "2026-10"
    r = monthly.monthly(db, tenant.id, month, NOW)
    assert (r["contacted"], r["replied"], r["positive"], r["booked"], r["returned"]) == (8, 3, 1, 3, 2)
    assert (r["estimated_revenue"], r["no_price"], r["visit_day_sales"], r["visits_with_sale"], r["upcoming"]) == (210.0, 1, 150.0, 1, 1)
    assert r["updating"] is False and r["possible_bookings"] == 1
    by = {c["channel"]: (c["booked"], c["returned"], c["estimated_revenue"], c["no_price"], c["visit_day_sales"]) for c in r["by_channel"]}
    assert by == {"telephone": (1, 1, 120.0, 0, 150.0), "whatsapp": (1, 1, 90.0, 0, 0.0),
                  "planity": (1, 0, 0.0, 1, 0.0), "unknown": (0, 0, 0.0, 0, 0.0)}

    current = monthly.monthly(db, tenant.id, "2026-12", NOW)
    assert (current["contacted"], current["updating"]) == (1, True)

    cost = service.report(db, tenant.id, month, NOW)
    assert [(d["date"], d["messages"], d["costs"], d["unpriced"]) for d in cost["days"]] == [
        ("2026-10-06", 2, {"EUR": 0.2}, 0), ("2026-10-12", 1, {}, 1)]
    assert cost["total"] == {"messages": 3, "unpriced": 1, "costs": {"EUR": 0.2}}

    alba = db.scalar(select(Patient).where(Patient.tenant_id == tenant.id, Patient.first_name == "Alba"))
    erasure.anonymise(db, alba, "o@sample-test.example")
    assert monthly.monthly(db, tenant.id, month, NOW) == r
