"""The clinic's services: one list for the whole product.

Services come from three places, and all three end up in the same rows:
- the clinic's visit exports (every service seen in a visit is learned, with its category, duration and price);
- a services file uploaded on the Services page (a price list, or any sheet with a service name column);
- a person, on the Services page.

A service a person changed keeps their values: a later file adds its visits but never overwrites what staff set.
The AI is only asked for the rebooking interval of a service, and it gets the service names and categories only.
"""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules import ai_agent
from app.modules.clinic_services import intervals
from app.modules.clinic_services.models import ClinicService
from app.modules.tenancy import Tenant, tenant_lang

MAX_DAYS = 730
MAX_MINUTES = 24 * 60
MAX_PRICE = Decimal("1000000")
FILLABLE = ("category", "duration_minutes", "price")  # what a file may fill in on a service staff set by hand


class ServiceError(ValueError):
    """A value staff or a file gave that cannot be saved. The message is shown as is."""


def key_for(name: str) -> str:
    return intervals.norm(name)[:200]


def view(s: ClinicService) -> dict:
    return {"id": str(s.id), "name": s.name, "category": s.category, "family": s.family, "interval_days": s.interval_days,
            "is_addon": s.is_addon, "enabled": s.enabled, "duration_minutes": s.duration_minutes,
            "price": float(s.price) if s.price is not None else None, "notes": s.notes or "", "source": s.source,
            "reason": s.reason, "visits": s.visits, "updated_at": s.updated_at.isoformat() if s.updated_at else None}


def all_services(db: Session, tenant_id: uuid.UUID) -> list[ClinicService]:
    return list(db.scalars(select(ClinicService).where(ClinicService.tenant_id == tenant_id)
                           .order_by(ClinicService.family, ClinicService.visits.desc(), ClinicService.name)))


def list_services(db: Session, tenant_id: uuid.UUID) -> list[dict]:
    return [view(s) for s in all_services(db, tenant_id)]


def by_key(db: Session, tenant_id: uuid.UUID) -> dict[str, ClinicService]:
    """Every service of the clinic by its key, for Nurture's cycles."""
    return {s.key: s for s in all_services(db, tenant_id)}


def sold(db: Session, tenant_id: uuid.UUID) -> list[tuple[str, str | None]]:
    """(name, category) of every service the clinic offers, for the criteria in admin. Switched-off services are left out."""
    return [(s.name, s.category) for s in all_services(db, tenant_id) if s.enabled and s.name.strip()]


def switched_off(db: Session, tenant_id: uuid.UUID) -> set[str]:
    """Keys of the services staff switched off. They are not offered anywhere, even when past visits name them."""
    return {s.key for s in all_services(db, tenant_id) if not s.enabled}


def _get(db: Session, tenant_id: uuid.UUID, service_id: uuid.UUID) -> ClinicService:
    s = db.get(ClinicService, service_id)
    if s is None or s.tenant_id != tenant_id:
        raise LookupError("service not found")
    return s


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------

def _text(v, limit: int) -> str:
    return " ".join(str(v or "").split())[:limit]


def _days(v) -> int | None:
    if v is None or v == "":
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ServiceError("Rebook after must be a number of days") from None
    if not 1 <= n <= MAX_DAYS:
        raise ServiceError(f"Rebook after must be between 1 and {MAX_DAYS} days")
    return n


def _minutes(v) -> int | None:
    if v is None or v == "":
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ServiceError("The duration must be a number of minutes") from None
    if not 1 <= n <= MAX_MINUTES:
        raise ServiceError("The duration must be between 1 minute and 24 hours")
    return n


def _price(v) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        d = Decimal(str(v)).quantize(Decimal("0.01"))
    except ArithmeticError:
        raise ServiceError("The price must be a number") from None
    if d < 0:
        raise ServiceError("The price must be 0 or more")
    if d >= MAX_PRICE:
        raise ServiceError("The price must be less than 1,000,000")
    return d


def _apply(s: ClinicService, values: dict) -> None:
    """Set what `values` holds, checked. Keys that are missing are left as they are."""
    if "name" in values:
        name = _text(values["name"], 300)
        if not name:
            raise ServiceError("The service needs a name")
        s.name = name
    if "category" in values:
        s.category = _text(values["category"], 300) or None
    if "family" in values:
        s.family = _text(values["family"], 200)
    if "interval_days" in values:
        s.interval_days = _days(values["interval_days"])
    if "duration_minutes" in values:
        s.duration_minutes = _minutes(values["duration_minutes"])
    if "price" in values:
        s.price = _price(values["price"])
    if "notes" in values:
        s.notes = str(values["notes"] or "").strip()[:1000]
    for k in ("is_addon", "enabled"):
        if k in values and values[k] is not None:
            setattr(s, k, bool(values[k]))
    if s.is_addon:
        s.interval_days = None  # an add-on is sold with another treatment: it has no reminder of its own
    s.family = s.family or intervals.family_for(s.name, s.category)


# ---------------------------------------------------------------------------
# Staff
# ---------------------------------------------------------------------------

def create_service(db: Session, tenant: Tenant, values: dict) -> dict:
    name = _text(values.get("name"), 300)
    if not name:
        raise ServiceError("The service needs a name")
    key = key_for(name)
    if not key:
        raise ServiceError("The service name needs at least one letter or digit")
    if db.scalar(select(ClinicService.id).where(ClinicService.tenant_id == tenant.id, ClinicService.key == key)):
        raise ServiceError(f"There is already a service called {name}")
    s = ClinicService(tenant_id=tenant.id, key=key, name=name, source="staff", reason="", visits=0, enabled=True, is_addon=False)
    if "interval_days" not in values and not values.get("is_addon"):  # no days given: start from our rule, and say so
        s.interval_days, s.reason = intervals.rule_interval(name, values.get("category"))
        s.source = "rule"  # a suggestion, listed as "not checked yet" until someone sets the days
    _apply(s, {**values, "name": name})
    db.add(s)
    db.flush()
    return view(s)


def update_service(db: Session, tenant: Tenant, service_id: uuid.UUID, values: dict) -> dict:
    s = _get(db, tenant.id, service_id)
    if "name" in values:
        key = key_for(_text(values["name"], 300))
        if not key:
            raise ServiceError("The service needs a name")
        if key != s.key and db.scalar(select(ClinicService.id).where(ClinicService.tenant_id == tenant.id, ClinicService.key == key)):
            raise ServiceError("Another service already has this name")
        # The key stays: it is how visits in the clinic's files find this service. A new name is only what staff see.
    if "family" in values and not _text(values["family"], 200):
        raise ServiceError("The reminder group needs a name")
    _apply(s, values)
    s.source, s.reason = "staff", ""
    db.flush()
    return view(s)


def delete_service(db: Session, tenant: Tenant, service_id: uuid.UUID) -> str:
    """Remove a service. One the clinic's visits use is switched off instead, or the next file would add it again."""
    s = _get(db, tenant.id, service_id)
    name = s.name
    if s.visits:
        s.enabled, s.source = False, "staff"
    else:
        db.delete(s)
    db.flush()
    return name


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def _file_price(v) -> Decimal | None:
    """A price read from visits: a refund (below 0) or a number too large is not a price for the service."""
    try:
        return _price(v)
    except ServiceError:
        return None


def learn(db: Session, tenant: Tenant, seen: dict[str, dict], recount: bool = False, report: dict | None = None) -> int:
    """Services found in the clinic's visits. `seen`: key -> {name, category, visits, duration_minutes?, price?}.
    New services get our rule's interval, then the AI's when it is on. Known services get their visit count (added,
    or replaced when `recount` gives totals) and any duration, price or category they had none of. Returns how many
    are new; `report["ai_intervals"]` says how many of them the AI set (it got their names and categories only)."""
    existing = by_key(db, tenant.id)
    new = []
    for key, s in seen.items():
        row = existing.get(key)
        if row is not None:
            row.visits = s["visits"] if recount else (row.visits or 0) + s["visits"]
            row.category = row.category or s.get("category")
            row.duration_minutes = row.duration_minutes or s.get("duration_minutes")
            row.price = row.price if row.price is not None else _file_price(s.get("price"))
            continue
        days, why = intervals.rule_interval(s["name"], s.get("category"))
        row = ClinicService(tenant_id=tenant.id, key=key, name=s["name"][:300], category=s.get("category"),
                            family=intervals.family_for(s["name"], s.get("category")), interval_days=days,
                            is_addon=intervals.is_addon(s["name"]), enabled=True, source="rule", reason=why,
                            visits=s["visits"], duration_minutes=s.get("duration_minutes"), price=_file_price(s.get("price")), notes="")
        db.add(row)
        new.append(row)
    db.flush()
    ai = apply_ai(new, tenant_lang(tenant)) if new else 0
    if report is not None:
        report["ai_intervals"] = ai
    return len(new)


def save_from_file(db: Session, tenant: Tenant, rows: list[dict]) -> dict:
    """Rows of a services file: {name, category?, family?, interval_days?, is_addon?, enabled?, duration_minutes?, price?}.
    A new name adds a service. A known one gets the file's values, unless staff changed it by hand on the Services page.
    A row with a value that cannot be read is left out and reported. Returns counts and the problems."""
    existing = by_key(db, tenant.id)
    added, updated, kept, problems, fresh = 0, 0, 0, [], []
    for r in rows:
        line = r.pop("_row", None)
        name = _text(r.get("name"), 300)
        key = key_for(name)
        if not key:
            continue
        row = existing.get(key)
        try:
            if row is None:
                row = ClinicService(tenant_id=tenant.id, key=key, name=name, source="file", reason="", visits=0, enabled=True,
                                    is_addon=False, notes="")
                if r.get("interval_days") in (None, "") and not r.get("is_addon"):
                    row.interval_days, row.reason = intervals.rule_interval(name, r.get("category"))
                    row.source = "rule"
                _apply(row, {k: v for k, v in r.items() if v not in (None, "")})
                db.add(row)
                existing[key] = row
                fresh.append(row)
                added += 1
            elif row.source == "staff":
                # Set by a person: keep every choice they made. "No reminder", off and add-on are choices too, not empty
                # fields, so a file never touches the reminder, the group or the switches. It only fills a missing
                # category, duration or price.
                _apply(row, {k: v for k, v in r.items()
                             if k in FILLABLE and v not in (None, "") and getattr(row, k, None) in (None, "")})
                kept += 1
            else:
                _apply(row, {k: v for k, v in r.items() if v not in (None, "") and k != "name"})
                if r.get("interval_days") not in (None, ""):
                    row.source, row.reason = "file", ""
                updated += 1
        except ServiceError as exc:
            problems.append(f"row {line}: {exc}" if line else str(exc))
    db.flush()
    ai = apply_ai([s for s in fresh if s.source == "rule"], tenant_lang(tenant)) if fresh else 0
    return {"services": added + updated + kept, "new_services": added, "updated_services": updated,
            "kept_services": kept, "ai_intervals": ai, "problems": problems}


# ---------------------------------------------------------------------------
# AI: the rebooking interval only, from the service name and category
# ---------------------------------------------------------------------------

def apply_ai(rows: list[ClinicService], lang: str) -> int:
    advice = ai_agent.suggest_service_intervals([{"name": r.name, "category": r.category} for r in rows], lang)
    if not advice:
        return 0
    by_name = {a["name"]: a for a in advice}
    n = 0
    for r in rows:
        a = by_name.get(r.name)
        if a is None or r.source in ("staff", "file"):
            continue
        r.interval_days, r.is_addon, r.family = a["interval_days"], a["is_addon"], a["family"] or r.family
        r.reason, r.source = a["reason"], "ai"
        if r.is_addon:
            r.interval_days = None
        n += 1
    return n


def ask_ai_again(db: Session, tenant: Tenant) -> dict:
    """Ask the AI again for every service that no person and no services file set."""
    rows = [s for s in all_services(db, tenant.id) if s.source in ("rule", "ai")]
    if not rows:
        return {"updated": 0, "ai": True, "asked": 0}
    n = apply_ai(rows, tenant_lang(tenant))
    db.flush()
    return {"updated": n, "ai": n > 0, "asked": len(rows)}
