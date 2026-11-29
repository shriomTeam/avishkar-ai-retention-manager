"""Generate SYNTHETIC medspa patient data calibrated to published US / Canada industry benchmarks.

No real people: names are random combinations, phones use the reserved fictional 555-01XX range, emails use
example.com (RFC 2606). The numbers in CONFIG come from the research report in
reports/Medspa patient data benchmarks.md; each one notes its source there.

Output (Zenoti export column names, so the app's Zenoti CSV import reads them directly):
  clients.csv        one row per patient
  appointments.csv   every visit, no-show, cancellation and future booking
  sales.csv          one row per invoice line (service + optional retail product)
  patients_overview.csv  one row per patient with totals, for looking at the data in a spreadsheet

Usage:  python3 demo-data/generate_medspa_csv.py [--country US|CA] [--patients 600] [--seed 2026] [--out demo-data/us]
"""

from __future__ import annotations

import argparse
import csv
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------------------
# Calibration (see the research report for sources). Prices: (low, typical, high) per visit.
# ---------------------------------------------------------------------------

CONFIG = {
    "US": {
        "currency": "USD", "clinic": "Lumen Aesthetics & Wellness", "city": "Scottsdale, AZ",
        "timezone": "America/Phoenix", "area_codes": ["480", "602", "623", "520", "928", "505", "702"],
        "price_factor": 1.0,
    },
    "CA": {
        "currency": "CAD", "clinic": "Lumen Aesthetics & Wellness", "city": "Toronto, ON",
        "timezone": "America/Toronto", "area_codes": ["416", "647", "437", "905", "289", "365", "705"],
        "price_factor": 1.0,  # Canadian clinics charge about the same numbers in CAD as US clinics in USD
    },
}

# name, category, (low, typical, high) USD per visit, cadence days (min, max), series length or None
TREATMENTS = {
    # Neurotoxin: $13/unit median (Pabau, 562 price lists, Nov 2026) x 20-60 units; ASPS avg fee $435 (2023)
    "Botox (neurotoxin)":     ("Injectables", (260, 450, 800), (84, 120), None),
    # Filler: ASPS avg $715/syringe (2023); $600-1,500 (2026 ranges). Re-treat 6-18 months
    "Dermal filler":          ("Injectables", (600, 750, 1500), (180, 450), None),
    # HydraFacial: $150-350, RealSelf avg $209-225. Facials every 4-8 weeks
    "HydraFacial":            ("Skin", (150, 215, 350), (28, 56), None),
    # Laser hair removal: $50-600 per area; 6-8 sessions 4-6 weeks apart
    "Laser hair removal":     ("Laser", (100, 250, 600), (28, 49), 7),
    # Superficial peels $100-600, every 2-4 weeks
    "Chemical peel":          ("Skin", (100, 200, 600), (14, 28), 4),
    # Microneedling $200-700; 3-6 sessions 4-6 weeks apart
    "Microneedling":          ("Skin", (200, 400, 700), (28, 42), 4),
    # IPL: no 2025-26 per-session source; inferred from course totals
    "IPL photofacial":        ("Laser", (300, 400, 600), (28, 42), 3),
    # CoolSculpting $600-1,500 per cycle ($800 most common); 1-3 cycles a visit
    "CoolSculpting":          ("Body", (800, 1600, 3000), (42, 70), 2),
    # IV drip $100-500; weekly for 2-4 weeks, then monthly
    "IV therapy":             ("Wellness", (100, 200, 500), (7, 35), None),
    # GLP-1 at aesthetic practices: semaglutide ~$350/mo, tirzepatide ~$485/mo (Sep 2025); telehealth median $175
    "GLP-1 weight loss":      ("Weight loss", (175, 350, 485), (28, 31), 6),
}
# Retail is 10-20% of medspa revenue (AmSpa 2024, second-hand). Attach rate is an inference to land near that.
RETAIL = [("Medical-grade SPF 50", 52), ("Vitamin C serum", 135), ("Retinol cream", 110), ("Hydrating cleanser", 42),
          ("Growth factor serum", 165)]
RETAIL_ATTACH = 0.32

# Who the patients are. weight = share of the patient base.
#   treatments: (name, weight) the patient's main treatment
#   visits: range of completed visits before they stop; churn_after_days: chance they lapse after a visit
ARCHETYPES = {
    "injectable_regular": dict(weight=0.20, treatments=[("Botox (neurotoxin)", 8), ("Dermal filler", 2)], visits=(4, 12), lapse=0.08),
    "skin_member":        dict(weight=0.10, treatments=[("HydraFacial", 6), ("Chemical peel", 2), ("Microneedling", 2)], visits=(6, 18), lapse=0.10),
    "laser_series":       dict(weight=0.08, treatments=[("Laser hair removal", 6), ("IPL photofacial", 3)], visits=(2, 8), lapse=0.15),
    "body":               dict(weight=0.05, treatments=[("CoolSculpting", 1)], visits=(1, 3), lapse=0.35),
    "wellness":           dict(weight=0.06, treatments=[("IV therapy", 3), ("GLP-1 weight loss", 4)], visits=(2, 7), lapse=0.30),
    "one_and_done":       dict(weight=0.40, treatments=[("Botox (neurotoxin)", 4), ("HydraFacial", 3), ("Chemical peel", 1),
                                                         ("Laser hair removal", 1), ("Dermal filler", 1)], visits=(1, 1), lapse=1.0),
    "lapsed_regular":     dict(weight=0.13, treatments=[("Botox (neurotoxin)", 5), ("Dermal filler", 2), ("HydraFacial", 2),
                                                         ("Microneedling", 1)], visits=(2, 9), lapse=1.0),
}
NO_SHOW_RATE = 0.045        # Zenoti 2026 benchmark report: 4-5% (2024-2025)
LATE_CANCEL_RATE = 0.12     # Zenoti: 14-16% cancellations; Mangomint: 13.6%
FUTURE_BOOKED_SHARE = 0.45     # rebook-at-checkout 40-50% (vendor estimate)
BOOKING_LEAD_DAYS = (2, 21)
SMS_OPT_IN = 0.55            # assumption: no published medspa figure (research suggests 40-70%)
EMAIL_OPT_IN = 0.65          # assumption: research suggests 50-80% of records with an email
MISSING_EMAIL = 0.06         # assumption
FEMALE_SHARE = 0.89          # AmSpa 2024 State of the Industry (2023 data)
AGE_BRACKETS = [((21, 34), 0.22), ((35, 54), 0.54), ((55, 74), 0.24)]  # AmSpa 2024, female patients
WEEKDAY_WEIGHTS = [14, 16, 17, 17, 18.5, 15, 2.5]   # Mon..Sun; Mangomint: Friday busiest (18.5%)
HOUR_WEIGHTS = {9: 9, 10: 13.9, 11: 13, 12: 10, 13: 11, 14: 12, 15: 12, 16: 10, 17: 8, 18: 5}  # 10am busiest
HISTORY_YEARS = 3
PROVIDERS = [("Maya", "Patel", "Nurse Injector"), ("Daniel", "Okafor", "Nurse Practitioner"),
             ("Sofia", "Reyes", "Licensed Aesthetician"), ("Hannah", "Lee", "Laser Technician"),
             ("Dr. Alicia", "Grant", "Medical Director")]
PROVIDER_FOR = {"Injectables": [0, 1, 4], "Skin": [2], "Laser": [3], "Body": [3, 1], "Wellness": [1, 4],
                "Weight loss": [1, 4]}

FEMALE = ["Olivia", "Emma", "Ava", "Sophia", "Isabella", "Mia", "Charlotte", "Amelia", "Harper", "Evelyn", "Abigail",
          "Emily", "Ella", "Madison", "Scarlett", "Victoria", "Grace", "Chloe", "Camila", "Penelope", "Riley", "Layla",
          "Lily", "Nora", "Zoey", "Hannah", "Aria", "Natalie", "Lauren", "Jessica", "Ashley", "Sarah", "Megan",
          "Rachel", "Nicole", "Stephanie", "Jennifer", "Michelle", "Priya", "Ananya", "Mei", "Yuna", "Fatima",
          "Leila", "Gabriela", "Valentina", "Ximena", "Aaliyah", "Imani", "Keisha", "Claire", "Julia", "Kristen"]
MALE = ["James", "Michael", "David", "Daniel", "Ryan", "Matthew", "Andrew", "Christopher", "Jason", "Kevin",
        "Arjun", "Wei", "Omar", "Carlos", "Marcus", "Ethan", "Noah", "Liam", "Lucas", "Jordan"]
LAST = ["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis", "Rodriguez", "Martinez",
        "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson", "Thomas", "Taylor", "Moore", "Jackson", "Martin",
        "Lee", "Perez", "Thompson", "White", "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson",
        "Walker", "Young", "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill", "Flores", "Green",
        "Adams", "Nelson", "Baker", "Hall", "Rivera", "Campbell", "Mitchell", "Carter", "Roberts", "Patel",
        "Shah", "Chen", "Wang", "Kim", "Park", "Singh", "Tremblay", "Gagnon", "Roy", "Côté", "Bouchard", "MacDonald"]


@dataclass
class Visit:
    appointment_id: str
    service: str
    category: str
    provider: str
    start: datetime
    booked: datetime
    status: str  # Closed | No Show | Cancelled | New
    price: float
    invoice_id: str | None = None
    retail: tuple[str, float] | None = None


@dataclass
class PatientRow:
    guest_id: str
    first: str
    last: str
    gender: str
    birth_year: int
    email: str | None
    phone: str
    sms: bool
    email_opt: bool
    archetype: str
    visits: list[Visit] = field(default_factory=list)


def _price(rng, name: str, factor: float) -> float:
    low, typ, high = TREATMENTS[name][1]
    return round(rng.triangular(low, high, typ) * factor / 5) * 5


def _business_day(rng, t: datetime) -> datetime:
    """Move a date by 0-3 days so the weekday mix follows real booking patterns (few Sundays)."""
    options = [t + timedelta(days=d) for d in range(4)]
    return rng.choices(options, [WEEKDAY_WEIGHTS[o.weekday()] for o in options])[0]


def _pick(rng, weighted):
    names, weights = zip(*weighted)
    return rng.choices(names, weights)[0]


def generate(country: str, n: int, seed: int, now: datetime) -> tuple[dict, list[PatientRow]]:
    cfg = CONFIG[country]
    rng = random.Random(f"{seed}-{country}")  # US and CA get different people
    ns = uuid.UUID("6f1d3c2e-0000-4000-8000-000000000de0")
    tz = ZoneInfo(cfg["timezone"])
    phones = [f"{ac}555{n:04d}" for ac in cfg["area_codes"] for n in range(100, 200)]
    rng.shuffle(phones)
    archetypes = [(k, v["weight"]) for k, v in ARCHETYPES.items()]
    out: list[PatientRow] = []
    start_window = now - timedelta(days=365 * HISTORY_YEARS)

    for i in range(n):
        arch = _pick(rng, archetypes)
        a = ARCHETYPES[arch]
        female = rng.random() < FEMALE_SHARE
        first = rng.choice(FEMALE if female else MALE)
        last = rng.choice(LAST)
        (a_lo, a_hi) = _pick(rng, AGE_BRACKETS)
        age = rng.randint(a_lo, a_hi)
        gid = str(uuid.uuid5(ns, f"{country}-{seed}-{i}"))
        email = None if rng.random() < MISSING_EMAIL else \
            f"{first.lower().replace('.', '')}.{last.lower().replace('ô', 'o')}{rng.randint(1, 999)}@example.com"
        p = PatientRow(gid, first, last, "F" if female else "M", now.year - age, email, phones[i % len(phones)],
                       rng.random() < SMS_OPT_IN, bool(email) and rng.random() < EMAIL_OPT_IN, arch)

        main = _pick(rng, a["treatments"])
        lo, hi = a["visits"]
        target_visits = rng.randint(lo, hi)
        lo_gap, hi_gap = TREATMENTS[main][2]
        span = target_visits * (lo_gap + hi_gap) / 2
        # Recent first visits for new patients; lapsed patients stopped a while ago.
        if arch == "one_and_done":
            first_visit = now - timedelta(days=rng.uniform(25, 365 * HISTORY_YEARS))
        elif arch == "lapsed_regular":
            last_visit = now - timedelta(days=rng.uniform(100, 600))
            first_visit = last_visit - timedelta(days=span)
        else:
            latest_start = now - timedelta(days=max(span * 0.6, 20))
            first_visit = start_window + (latest_start - start_window) * rng.random() if latest_start > start_window \
                else start_window
        t = max(first_visit, start_window)
        done = 0
        while done < target_visits and t < now:
            service = main if rng.random() < 0.8 else _pick(rng, a["treatments"])
            cat = TREATMENTS[service][0]
            prov = PROVIDERS[rng.choice(PROVIDER_FOR[cat])]
            t = _business_day(rng, t)
            when = t.astimezone(tz).replace(hour=_pick(rng, list(HOUR_WEIGHTS.items())),
                                            minute=rng.choice([0, 15, 30, 45]), second=0, microsecond=0)
            when = when.astimezone(timezone.utc)  # clinic hours are local time
            booked = when - timedelta(days=rng.randint(*BOOKING_LEAD_DAYS))
            r = rng.random()
            status = "No Show" if r < NO_SHOW_RATE else "Cancelled" if r < NO_SHOW_RATE + LATE_CANCEL_RATE else "Closed"
            v = Visit(str(uuid.uuid5(ns, f"{gid}-{done}-{when.isoformat()}")), service, cat, f"{prov[0]} {prov[1]}",
                      when, booked, status, _price(rng, service, cfg["price_factor"]) if status == "Closed" else 0.0)
            if status == "Closed":
                v.invoice_id = str(uuid.uuid5(ns, f"inv-{v.appointment_id}"))
                if rng.random() < RETAIL_ATTACH:
                    name, price = rng.choice(RETAIL)
                    v.retail = (name, round(price * cfg["price_factor"]))
                done += 1
                gap = rng.uniform(TREATMENTS[service][2][0], TREATMENTS[service][2][1])
                # Some regulars drift: the gap grows, which the app reads as "overdue".
                if rng.random() < a["lapse"] * 0.3:
                    gap *= rng.uniform(1.3, 2.2)
            else:
                gap = rng.uniform(7, 21)  # they rebook soon after a miss, or not at all
            p.visits.append(v)
            t = t + timedelta(days=gap)
        # Active patients may already have the next visit booked.
        closed = [v for v in p.visits if v.status == "Closed"]
        seen_recently = bool(closed) and (now - closed[-1].start).days < hi_gap * 1.2
        if arch not in ("one_and_done", "lapsed_regular") and seen_recently and rng.random() < FUTURE_BOOKED_SHARE:
            when = max(t, now + timedelta(days=rng.randint(2, 30)))
            prov = PROVIDERS[rng.choice(PROVIDER_FOR[TREATMENTS[main][0]])]
            p.visits.append(Visit(str(uuid.uuid5(ns, f"{gid}-future")), main, TREATMENTS[main][0],
                                  f"{prov[0]} {prov[1]}",
                                  when.astimezone(tz).replace(hour=rng.choice([10, 11, 14]), minute=0, second=0,
                                                              microsecond=0).astimezone(timezone.utc),
                                  now - timedelta(days=rng.randint(1, 20)), "New",
                                  _price(rng, main, cfg["price_factor"])))
        out.append(p)
    meta = {"tz": tz, **cfg}
    return meta, out


def write(meta: dict, rows: list[PatientRow], out: Path, now: datetime) -> None:
    out.mkdir(parents=True, exist_ok=True)
    tz = meta["tz"]
    fmt = lambda d: d.astimezone(tz).strftime("%m/%d/%Y %I:%M %p")  # noqa: E731 - Zenoti export style

    with open(out / "clients.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Guest Id", "First Name", "Last Name", "Gender", "Birth Year", "Email", "Mobile Number",
                    "Receive Marketing SMS", "Receive Marketing Email"])
        for p in rows:
            w.writerow([p.guest_id, p.first, p.last, p.gender, p.birth_year, p.email or "", p.phone,
                        "Yes" if p.sms else "No", "Yes" if p.email_opt else "No"])

    with open(out / "appointments.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Appointment Id", "Guest Id", "Appointment Start Time", "Booked On", "Service", "Category",
                    "Therapist", "Status", "Price", "Invoice Id"])
        for p in rows:
            for v in p.visits:
                w.writerow([v.appointment_id, p.guest_id, fmt(v.start), fmt(v.booked), v.service, v.category,
                            v.provider, v.status, f"{v.price:.2f}" if v.status in ("Closed", "New") else "",
                            v.invoice_id or ""])

    with open(out / "sales.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Invoice No", "Invoice Id", "Guest Id", "Sale Date", "Item Name", "Item Type", "Qty",
                    "Sales(Inc. Tax)", "Status", "Sold By"])
        for p in rows:
            for v in p.visits:
                if v.status != "Closed":
                    continue
                no = "INV-" + v.invoice_id[:6].upper()
                w.writerow([no, v.invoice_id, p.guest_id, fmt(v.start), v.service, "Service", 1, f"{v.price:.2f}",
                            "Closed", v.provider])
                if v.retail:
                    w.writerow([no, v.invoice_id, p.guest_id, fmt(v.start), v.retail[0], "Product", 1,
                                f"{v.retail[1]:.2f}", "Closed", v.provider])

    with open(out / "patients_overview.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Guest Id", "Name", "Gender", "Age", "Profile", "Main Treatment", "Completed Visits",
                    "No Shows", "Cancellations", "First Visit", "Last Visit", "Days Since Last Visit",
                    "Next Booked", f"Lifetime Spend ({meta['currency']})", "SMS Opt-in", "Email Opt-in"])
        for p in rows:
            closed = [v for v in p.visits if v.status == "Closed"]
            future = [v for v in p.visits if v.status == "New"]
            spend = sum(v.price + (v.retail[1] if v.retail else 0) for v in closed)
            main = max({v.service for v in closed} or {""}, key=lambda s: sum(1 for v in closed if v.service == s))
            w.writerow([p.guest_id, f"{p.first} {p.last}", p.gender, now.year - p.birth_year,
                        p.archetype.replace("_", " "), main, len(closed),
                        sum(v.status == "No Show" for v in p.visits), sum(v.status == "Cancelled" for v in p.visits),
                        closed[0].start.astimezone(tz).date() if closed else "",
                        closed[-1].start.astimezone(tz).date() if closed else "",
                        (now - closed[-1].start).days if closed else "",
                        future[0].start.astimezone(tz).date() if future else "", f"{spend:.2f}",
                        "Yes" if p.sms else "No", "Yes" if p.email_opt else "No"])


def summarize(rows: list[PatientRow], now: datetime) -> dict:
    closed = [v for p in rows for v in p.visits if v.status == "Closed"]
    year = [v for v in closed if v.start > now - timedelta(days=365)]
    active = {p.guest_id for p in rows for v in p.visits if v.status == "Closed" and v.start > now - timedelta(days=365)}
    firsts = [p for p in rows if any(v.status == "Closed" for v in p.visits)]
    returned = [p for p in firsts if sum(v.status == "Closed" for v in p.visits) >= 2]
    all_appts = [v for p in rows for v in p.visits if v.status != "New"]
    rev = sum(v.price + (v.retail[1] if v.retail else 0) for v in year)
    return {
        "patients": len(rows), "active_12m": len(active), "visits_12m": len(year),
        "revenue_12m": round(rev), "avg_ticket": round(rev / max(len(year), 1)),
        "visits_per_active_patient_12m": round(len(year) / max(len(active), 1), 1),
        "second_visit_rate": round(len(returned) / max(len(firsts), 1), 2),
        "no_show_rate": round(sum(v.status == "No Show" for v in all_appts) / max(len(all_appts), 1), 3),
        "sms_opt_in": round(sum(p.sms for p in rows) / len(rows), 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--country", choices=["US", "CA"], default="US")
    ap.add_argument("--patients", type=int, default=1500)  # ~1,000 active a year, like a single-location medspa
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    meta, rows = generate(args.country, args.patients, args.seed, now)
    out = Path(args.out or Path(__file__).parent / args.country.lower())
    write(meta, rows, out, now)
    print(f"wrote {out}:", summarize(rows, now))


if __name__ == "__main__":
    main()
