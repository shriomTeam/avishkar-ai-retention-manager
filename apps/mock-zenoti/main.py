"""Mock Zenoti server for local development and tests.

Implements the Zenoti v1 endpoints our connector uses, with the shapes in docs.zenoti.com:
GET /v1/centers, /v1/guests, /v1/guests/{id}, /v1/appointments, /v1/guests/{id}/Packages, /v1/guests/{id}/memberships.
Data is generated once at start-up, relative to today, so the rule engine always has a mix of patients.
Auth: header `Authorization: apikey mock-key`. Set MOCK_RATE_LIMIT=60 to test 429 handling.
"""

import os
import random
import time
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response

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


def _appt(rng, guest_id, service, provider, when: datetime, status: int, created: datetime):
    name, price = service
    return {
        "appointment_id": str(uuid.uuid5(NS, f"{guest_id}-{when.isoformat()}-{name}")),
        "appointment_group_id": str(uuid.uuid4()), "invoice_id": str(uuid.uuid4()),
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
            APPOINTMENTS.append(_appt(rng, gid, service, provider, when, 1, when - timedelta(days=rng.randint(3, 14))))
        for m in range(misses):
            when = t + timedelta(days=cadence * (m + 1) * 0.6)
            if when < now:
                APPOINTMENTS.append(_appt(rng, gid, service, provider, when, -2 if m % 2 == 0 else -1, when - timedelta(days=10)))
        if future_in is not None:
            when = now + timedelta(days=future_in)
            APPOINTMENTS.append(_appt(rng, gid, service, provider, when, 0, now - timedelta(days=2)))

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
