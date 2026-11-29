"""Mock Zenoti server for local development and tests.

Implements the Zenoti v1 endpoints our connector uses, with the shapes in docs.zenoti.com:
GET /v1/centers, /v1/guests, /v1/guests/{id}, /v1/appointments, /v1/guests/{id}/Packages, /v1/guests/{id}/memberships,
POST /v1/reports/sales/accrual_basis/flat_file, GET /v1/invoices/{id}, /v1/centers/{id}/employees,
/v1/Centers/{id}/services, /v1/inventory/stock.
Data is generated once at start-up, relative to today, so the rule engine always has a mix of patients.
Auth: header `Authorization: apikey mock-key`. Set MOCK_RATE_LIMIT=60 to test 429 handling.

The same data also feeds the other two ingestion pipes (no auth, local only):
  GET  /mock/exports/{guests|appointments|sales}.csv   Zenoti-style CSV exports, for the CSV pipe
  POST /mock/webhooks/fire                             sends Zenoti webhook events to the app, for the webhook pipe
       body: {"token": "<webhook token>", "scenario": "new_guest|new_booking|checkout|cancel|all"}
       Each scenario also changes the mock data, so a later API sync agrees with what the webhook said.
"""

import csv
import io
import json
import os
import random
import urllib.request
import time
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Response

API_KEY = os.environ.get("MOCK_API_KEY", "mock-key")
RATE_LIMIT = int(os.environ.get("MOCK_RATE_LIMIT", "0"))
CENTER_ID = "11111111-1111-4111-8111-111111111111"
NS = uuid.UUID("5f0c1c1e-0000-4000-8000-000000000000")

SERVICES = [("Botox", 450), ("Filler", 750), ("Laser Hair Removal", 200), ("HydraFacial", 180), ("CoolSculpting", 1200)]
PROVIDERS = [("Anita", "Patel"), ("Raj", "Mehta"), ("Amanda", "Brooks")]
FIRST = ["Priya", "Jennifer", "Maria", "Sarah", "Amanda", "Rebecca", "Emma", "Olivia", "Sophia", "Isabella", "Mia",
         "Charlotte", "Harper", "Grace", "Lily", "Zoe", "Avery", "Scarlett", "Nora", "Luna", "Ella", "Chloe", "Ruby", "Ivy"]
LAST = ["Sharma", "Chen", "Rodriguez", "Mitchell", "Walsh", "Kim", "Thompson", "Johnson", "Williams", "Brown", "Davis",
        "Miller", "Wilson", "Anderson", "Martinez", "Taylor", "Garcia", "Lee", "Clark", "White", "Hall", "Young"]

app = FastAPI(title="Mock Zenoti")
_calls: list[float] = []


def auth(authorization: str = Header(default="")):
    if authorization != f"apikey {API_KEY}":
        raise HTTPException(401, "Unauthorized")
    if RATE_LIMIT:
        now = time.monotonic()
        _calls[:] = [t for t in _calls if now - t < 60]
        if len(_calls) >= RATE_LIMIT:
            raise HTTPException(429, "Too many requests", headers={"Retry-After": "2"})
        _calls.append(now)


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%S")


# ---------- data generation ----------

GUESTS: dict[str, dict] = {}
APPOINTMENTS: list[dict] = []
PACKAGES: dict[str, list[dict]] = {}


def _appt(rng, guest_id, service, provider, when: datetime, status: int, created: datetime, key: str | None = None):
    """`key` keeps ids stable across restarts (times move with today's date, ids must not)."""
    name, price = service
    appt_id = str(uuid.uuid5(NS, f"{guest_id}-{key or when.isoformat()}-{name}"))
    return {
        "appointment_id": appt_id,
        "appointment_group_id": str(uuid.uuid5(NS, f"group-{appt_id}")), "invoice_id": str(uuid.uuid5(NS, f"inv-{appt_id}")),
        "service": {"id": str(uuid.uuid5(NS, name)), "name": name},
        "start_time": _iso(when), "start_time_utc": _iso(when), "end_time": _iso(when + timedelta(minutes=45)),
        "status": status, "creation_date": _iso(created),
        "guest": {"id": guest_id}, "therapist": {"first_name": provider[0], "last_name": provider[1]},
        "price": {"final": price} if status == 1 else None,
    }


def generate():
    rng = random.Random(42)
    now = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    n = 0

    def add_guest(archetype: str, consent=(True, True)):
        nonlocal n
        n += 1
        gid = str(uuid.uuid5(NS, f"guest-{n}"))
        first, last = rng.choice(FIRST), rng.choice(LAST)
        GUESTS[gid] = {
            "id": gid, "code": "", "center_id": CENTER_ID,
            "personal_info": {"first_name": first, "last_name": last, "email": f"{first}.{last}{n}@example.com".lower(),
                              "mobile_phone": {"country_code": 225, "number": f"602555{1000 + n:04d}"}},
            "preferences": {"receive_marketing_sms": consent[0], "receive_marketing_email": consent[1]},
        }
        return gid

    def history(gid, service, provider, cadence, last_days_ago, visits, future_in=None, misses=0):
        t = now - timedelta(days=last_days_ago)
        for i in range(visits):
            when = t - timedelta(days=cadence * i)
            APPOINTMENTS.append(_appt(rng, gid, service, provider, when, 1, when - timedelta(days=rng.randint(3, 14)),
                                      key=f"visit-{i}"))
        for m in range(misses):
            when = t + timedelta(days=cadence * (m + 1) * 0.6)
            if when < now:
                APPOINTMENTS.append(_appt(rng, gid, service, provider, when, -2 if m % 2 == 0 else -1,
                                          when - timedelta(days=10), key=f"miss-{m}"))
        if future_in is not None:
            when = now + timedelta(days=future_in)
            APPOINTMENTS.append(_appt(rng, gid, service, provider, when, 0, now - timedelta(days=2), key="future"))

    for _ in range(20):  # loyal regulars
        s, pr = rng.choice(SERVICES), rng.choice(PROVIDERS)
        history(add_guest("loyal"), s, pr, rng.randint(60, 90), rng.randint(8, 35), rng.randint(3, 8),
                future_in=rng.choice([None, 14, 21]))
    for _ in range(8):  # at risk: overdue and missing appointments
        s, pr = rng.choice(SERVICES[:4]), rng.choice(PROVIDERS)
        history(add_guest("risk"), s, pr, rng.randint(40, 50), rng.randint(62, 70), rng.randint(4, 6), misses=2)
    for _ in range(22):  # dormant
        s, pr = rng.choice(SERVICES), rng.choice(PROVIDERS)
        consent = rng.choice([(True, True), (True, True), (False, True), (False, False)])
        history(add_guest("dormant", consent), s, pr, rng.randint(60, 100), rng.randint(95, 300), rng.randint(2, 9))
    for _ in range(10):  # one visit, no rebooking
        s, pr = rng.choice(SERVICES), rng.choice(PROVIDERS)
        history(add_guest("onevisit"), s, pr, 30, rng.randint(40, 58), 1)
    for _ in range(6):  # package about to expire
        s, pr = rng.choice(SERVICES[2:4]), rng.choice(PROVIDERS)
        gid = add_guest("package")
        history(gid, s, pr, 30, rng.randint(25, 40), 4, future_in=None)
        PACKAGES[gid] = [{
            "user_package_id": str(uuid.uuid5(NS, f"pkg-{gid}")), "status": 1,
            "package": {"id": str(uuid.uuid4()), "name": f"{s[0]} 6-session package"},
            "date": {"start": _iso(now - timedelta(days=150)), "end": _iso(now + timedelta(days=rng.randint(5, 12)))},
            "services": [{"total": 6, "used": 3, "balance": rng.randint(2, 3)}], "products": [],
        }]
    for _ in range(8):  # new patients
        s, pr = rng.choice(SERVICES), rng.choice(PROVIDERS)
        history(add_guest("new"), s, pr, 30, rng.randint(1, 10), 1, future_in=rng.choice([None, 30]))

    for _ in range(4):  # loyal patients who visited a few days ago: Growth (review request)
        s, pr = rng.choice(SERVICES[:4]), rng.choice(PROVIDERS)
        history(add_guest("growth"), s, pr, rng.randint(40, 55), rng.randint(3, 8), rng.randint(4, 7))
    for _ in range(4):  # regulars with a booked visit soon and no membership: Upsell
        s, pr = rng.choice(SERVICES[:2]), rng.choice(PROVIDERS)
        history(add_guest("upsell"), s, pr, rng.randint(40, 55), rng.randint(30, 45), rng.randint(4, 6),
                future_in=rng.randint(3, 10))

generate()


# ---------- endpoints ----------

@app.get("/healthz")
def healthz():
    return {"ok": True, "guests": len(GUESTS)}


@app.get("/v1/centers", dependencies=[Depends(auth)])
def centers(page: int = 1, size: int = 10):
    return {"centers": [{"id": CENTER_ID, "code": "radiance", "name": "Radiance Aesthetics - Scottsdale",
                         "display_name": "Radiance Aesthetics", "location": {"time_zone": {"standard_name": "US Mountain Standard Time"}}}],
            "page_info": {"total": 1, "page": page, "size": size}, "error": None}


@app.get("/v1/guests", dependencies=[Depends(auth)])
def guests(center_id: str, last_updated: date | None = None, page: int = 1, size: int = Query(10)):
    if size > 100:
        raise HTTPException(422, "You cannot request more than 100 items.")
    if center_id != CENTER_ID:
        raise HTTPException(404, "Center not found")
    items = [{**g, "preferences": None} for g in GUESTS.values()]  # the list has no consent flags, like real Zenoti
    sl = items[(page - 1) * size: page * size]
    return {"guests": sl, "page_info": {"total": len(items), "page": page, "size": size}}


@app.get("/v1/guests/{guest_id}", dependencies=[Depends(auth)])
def guest(guest_id: str):
    g = GUESTS.get(guest_id)
    if not g:
        raise HTTPException(404, "Guest not found")
    return g


@app.get("/v1/appointments", dependencies=[Depends(auth)])
def appointments(center_id: str, start_date: date, end_date: date, include_no_show_cancel: bool = False):
    if not (0 < (end_date - start_date).days <= 7):
        raise HTTPException(400, "start_date and end_date must differ and span at most 7 days")
    out = []
    for a in APPOINTMENTS:
        d = datetime.fromisoformat(a["start_time_utc"]).date()
        if start_date <= d < end_date and (include_no_show_cancel or a["status"] >= 0):
            out.append(a)
    return Response(content=__import__("json").dumps(out), media_type="application/json")


@app.get("/v1/guests/{guest_id}/Packages", dependencies=[Depends(auth)])
def packages(guest_id: str, center_id: str, show_redeemable: bool = True, page_num: int = 1, page_size: int = 10):
    return PACKAGES.get(guest_id, [])


@app.get("/v1/guests/{guest_id}/memberships", dependencies=[Depends(auth)])
def memberships(guest_id: str, center_id: str, is_active: int = -1):
    return {"guest_memberships": []}


# ---------- sales, invoices, staff, services, inventory ----------

def _sales_rows() -> list[dict]:
    """One accrual-report row per closed appointment (one service line per invoice)."""
    rows = []
    for a in APPOINTMENTS:
        if a["status"] != 1:
            continue
        amount = (a["price"] or {}).get("final", 0)
        rows.append({
            "invoice_id": a["invoice_id"], "invoice_no": "INV-" + a["invoice_id"][:6].upper(),
            "invoice_date": a["start_time"], "invoice_closed_date": a["start_time"], "sale_date": a["start_time"],
            "guest_id": a["guest"]["id"], "item_id": a["service"]["id"], "item_name": a["service"]["name"],
            "item_type": "Service", "qty": 1, "price": amount, "sales_exc_tax": amount, "tax": 0,
            "sales_inc_tax": amount, "collected": amount, "status": "Closed",
            "sold_by": f"{a['therapist']['first_name']} {a['therapist']['last_name']}",
        })
    return rows


@app.post("/v1/reports/sales/accrual_basis/flat_file", dependencies=[Depends(auth)])
def sales_report(body: dict = Body(...), page: int = Query(1, alias="page"), size: int = Query(10, alias="size")):
    if CENTER_ID not in (body.get("center_ids") or []):
        raise HTTPException(404, "Center not found")
    start = datetime.fromisoformat(body["start_date"])
    end = datetime.fromisoformat(body["end_date"])
    if (end - start).days > 365:
        raise HTTPException(400, "Date range cannot exceed 365 days")
    rows = [r for r in _sales_rows() if start <= datetime.fromisoformat(r["sale_date"]) <= end]
    sl = rows[(page - 1) * size: page * size]
    return {"sales": sl, "page_info": {"total": len(rows), "page": page, "size": size}}


@app.get("/v1/invoices/{invoice_id}", dependencies=[Depends(auth)])
def invoice(invoice_id: str):
    a = next((x for x in APPOINTMENTS if x["invoice_id"] == invoice_id), None)
    if a is None:
        raise HTTPException(404, "Invoice not found")
    amount = (a["price"] or {}).get("final", 0)
    return {"invoice": {
        "id": invoice_id, "invoice_number": "INV-" + invoice_id[:6].upper(), "is_closed": a["status"] == 1,
        "is_refund": False, "invoice_date": a["start_time"], "center_id": CENTER_ID,
        "total_price": {"net_price": amount, "tax": 0, "sum_total": amount},
        "guest": {"id": a["guest"]["id"]},
        "invoice_items": [{"id": a["service"]["id"], "name": a["service"]["name"], "type": "Service",
                           "price": {"final": amount}, "quantity": 1}],
    }, "error": None}


@app.get("/v1/centers/{center_id}/employees", dependencies=[Depends(auth)])
def employees(center_id: str, page: int = 1, size: int = 10):
    items = [{"id": str(uuid.uuid5(NS, f"emp-{f}-{last}")), "code": f[:3].upper(),
              "personal_info": {"first_name": f, "last_name": last, "name": f"{f} {last}"},
              "job_info": {"id": "1", "name": "Aesthetic Nurse Injector"}} for f, last in PROVIDERS]
    return {"employees": items[(page - 1) * size: page * size],
            "page_info": {"total": len(items), "page": page, "size": size}}


@app.get("/v1/Centers/{center_id}/services", dependencies=[Depends(auth)])
def services(center_id: str, page: int = 1, size: int = 10, expand: str | None = None):
    items = [{"id": str(uuid.uuid5(NS, name)), "code": name[:4].upper(), "name": name, "duration": 45,
              "price_info": {"sale_price": price, "final_price": price},
              "additional_info": {"category": {"name": "Injectables" if name in ("Botox", "Filler") else "Aesthetics"}}}
             for name, price in SERVICES]
    return {"services": items[(page - 1) * size: page * size],
            "page_info": {"total": len(items), "page": page, "size": size}}


@app.get("/v1/inventory/stock", dependencies=[Depends(auth)])
def stock(center_id: str, inventory_date: date, product_type: int = 3):
    return {"list": [
        {"center_code": "radiance", "product_code": "BTX-100", "product_name": "Botox 100U vial",
         "category": "Injectables", "store_quantity": 12, "floor_quantity": 3, "total_quantity": 15},
        {"center_code": "radiance", "product_code": "SPF-50", "product_name": "Mineral SPF 50",
         "category": "Retail", "store_quantity": 40, "floor_quantity": 8, "total_quantity": 48},
    ]}


# ---------- CSV exports (CSV pipe) ----------

def _csv(header: list[str], rows: list[list]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=export.csv"})


def _local(iso: str) -> str:
    """Zenoti exports show center-local time as MM/DD/YYYY hh:mm AM. The mock stores UTC; Phoenix is UTC-7."""
    return (datetime.fromisoformat(iso) - timedelta(hours=7)).strftime("%m/%d/%Y %I:%M %p")


STATUS_WORD = {-2: "No Show", -1: "Cancelled", 0: "New", 1: "Closed", 2: "Checkin", 4: "Confirm"}


@app.get("/mock/exports/guests.csv")
def export_guests():
    rows = []
    for g in GUESTS.values():
        pi, pref = g["personal_info"], g["preferences"]
        rows.append([g["id"], pi["first_name"], pi["last_name"], pi["email"], pi["mobile_phone"]["number"],
                     "Yes" if pref["receive_marketing_sms"] else "No", "Yes" if pref["receive_marketing_email"] else "No"])
    return _csv(["Guest Id", "First Name", "Last Name", "Email", "Mobile Number", "Receive Marketing SMS",
                 "Receive Marketing Email"], rows)


@app.get("/mock/exports/appointments.csv")
def export_appointments():
    rows = [[a["appointment_id"], a["guest"]["id"], _local(a["start_time_utc"]), a["service"]["name"],
             f"{a['therapist']['first_name']} {a['therapist']['last_name']}", STATUS_WORD.get(a["status"], ""),
             f"{(a['price'] or {}).get('final', '')}", a["invoice_id"]] for a in APPOINTMENTS]
    return _csv(["Appointment Id", "Guest Id", "Appointment Start Time", "Service", "Therapist", "Status", "Price",
                 "Invoice Id"], rows)


@app.get("/mock/exports/sales.csv")
def export_sales():
    rows = [[r["invoice_no"], r["invoice_id"], r["guest_id"], _local(r["sale_date"]), r["item_name"], r["item_type"],
             r["qty"], f"{r['sales_inc_tax']:.2f}", r["status"]] for r in _sales_rows()]
    return _csv(["Invoice No", "Invoice Id", "Guest Id", "Sale Date", "Item Name", "Item Type", "Qty",
                 "Sales(Inc. Tax)", "Status"], rows)


# ---------- webhook events (webhook pipe) ----------

WEBHOOK_BASE = os.environ.get("WEBHOOK_BASE", "http://api:8000")
_event_n = 0


def _send(token: str, event_type: str, data: dict) -> dict:
    global _event_n
    _event_n += 1
    eid = str(uuid.uuid4())
    body = {"id": eid, "event_id": eid, "event_schema": "v1", "event_resource": event_type.split(".")[0],
            "event_type": event_type, "event_timestamp": _iso(datetime.now(timezone.utc)), "data": data}
    req = urllib.request.Request(f"{WEBHOOK_BASE}/webhooks/pms/{token}", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            result = json.loads(r.read() or b"{}")
            code = r.status
    except urllib.error.HTTPError as e:
        code, result = e.code, {"error": e.read().decode()[:200]}
    except OSError as e:
        code, result = 0, {"error": str(e)}
    return {"event_type": event_type, "http": code, "result": result}


def _new_guest(rng) -> str:
    n = len(GUESTS) + 1
    gid = str(uuid.uuid5(NS, f"guest-live-{n}-{uuid.uuid4()}"))
    first, last = rng.choice(FIRST), rng.choice(LAST)
    GUESTS[gid] = {
        "id": gid, "code": "", "center_id": CENTER_ID,
        "personal_info": {"first_name": first, "last_name": last, "email": f"{first}.{last}.new{n}@example.com".lower(),
                          "mobile_phone": {"country_code": 225, "number": f"602556{n:04d}"}},
        "preferences": {"receive_marketing_sms": True, "receive_marketing_email": True},
    }
    return gid


def _book(rng, gid: str) -> dict:
    now = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    a = _appt(rng, gid, rng.choice(SERVICES), rng.choice(PROVIDERS), now + timedelta(days=rng.randint(2, 14)), 0, now,
              key=f"live-{uuid.uuid4()}")
    APPOINTMENTS.append(a)
    return a


@app.post("/mock/webhooks/fire")
def fire(body: dict = Body(...)):
    token = body.get("token") or ""
    scenario = body.get("scenario", "all")
    if len(token) < 32:
        raise HTTPException(400, "Pass the connection's webhook token (from Connections > Zenoti > webhook URL)")
    rng = random.Random()
    sent = []
    if scenario in ("new_guest", "all"):
        gid = _new_guest(rng)
        sent.append(_send(token, "Guest.Created", GUESTS[gid]))
        a = _book(rng, gid)
        sent.append(_send(token, "AppointmentGroup.Created", {"guest": {"id": gid}, "appointments": [a]}))
    if scenario in ("new_booking", "all"):
        gid = rng.choice(list(GUESTS))
        a = _book(rng, gid)
        sent.append(_send(token, "AppointmentGroup.Created", {"guest": {"id": gid}, "appointments": [a]}))
    if scenario in ("checkout", "all"):
        booked = [a for a in APPOINTMENTS if a["status"] == 0]
        if booked:
            a = rng.choice(booked)
            name, price = next(s for s in SERVICES if s[0] == a["service"]["name"])
            a["status"], a["price"] = 1, {"final": price}
            sent.append(_send(token, "Appointment.Completed", {"appointment": a}))
            sent.append(_send(token, "Invoice.Closed", {"invoice": invoice(a["invoice_id"])["invoice"]}))
    if scenario in ("cancel", "all"):
        booked = [a for a in APPOINTMENTS if a["status"] == 0]
        if booked:
            a = rng.choice(booked)
            a["status"] = -1
            sent.append(_send(token, "AppointmentGroup.Status", {"guest": a["guest"], "appointments": [a]}))
    if not sent:
        raise HTTPException(400, "Unknown scenario. Use new_guest, new_booking, checkout, cancel or all")
    return {"sent": sent}
