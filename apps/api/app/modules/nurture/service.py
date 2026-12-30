"""Nurture: keep every client on their treatment cycle.

1. Import: any export (CSV or Excel, any columns, English or French) becomes patients and visits in the canonical
   tables, through the same normalizer as the other pipes. The mapping staff confirmed is kept for the next file.
2. Services: each service gets an interval (days until the next session), a family (services that share one cycle)
   and an add-on flag. The AI suggests them; simple rules are the backup; staff can change any of them.
3. Journeys: one per client and family, from the last visit. Stages: thanks (just visited), waiting, due_soon,
   due, overdue, lapsed, rebooked (a visit is booked), paused (staff stopped it).
4. Steps: thank-you after the visit, a reminder before the due date, a follow-up after it, then a call task for the
   front desk. Each step is an action: the AI writes the draft and a person approves it, like every other card.
   A new visit starts a new cycle. A booking stops the reminders.
"""

import hashlib
import logging
import math
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules import actions, ai_agent, audit, patients
from app.modules.connectors import AppointmentDTO, CanonicalEvent, GuestDTO
from app.modules.nurture import importer, intervals
from app.modules.nurture.models import NurtureImport, NurtureJourney, NurtureService
from app.modules.sync import Normalizer
from app.modules.tenancy import Tenant, merge_settings, tenant_lang, tenant_setting

log = logging.getLogger(__name__)
SOURCE = "csv"  # same source as the generic CSV pipe, so the same client in two files is one patient

# The workflow is a list of steps the clinic can change, add to and remove from. The four below are the default;
# their ids stay the same so journeys keep their history. A step fires `days` after the visit, before the due date,
# or after it (the due date = last visit + the service's interval). "message" = text or email, "call" = a front-desk task.
ANCHORS = ("after_visit", "before_due", "after_due")
STEP_ACTIONS = ("message", "call")
DEFAULT_STEPS = [
    {"id": "thanks", "name": "Thank-you", "anchor": "after_visit", "days": 1, "action": "message", "enabled": True,
     "instructions": ""},
    {"id": "reminder", "name": "Reminder", "anchor": "before_due", "days": 7, "action": "message", "enabled": True,
     "instructions": ""},
    {"id": "followup", "name": "Follow-up", "anchor": "after_due", "days": 7, "action": "message", "enabled": True,
     "instructions": ""},
    {"id": "call", "name": "Call", "anchor": "after_due", "days": 21, "action": "call", "enabled": True,
     "instructions": ""},
]
DEFAULT_WORKFLOW = {
    "steps": DEFAULT_STEPS,
    "daily_limit": 30,  # new cards a day at most, so a big import does not bury the front desk
}
MAX_STEPS = 10
DAYS_LIMITS = {"after_visit": (0, 60), "before_due": (0, 120), "after_due": (1, 365)}
WORKFLOW_LIMITS = {"daily_limit": (1, 500)}
OVERDUE_AFTER = 7  # days past the due date before a client counts as overdue rather than due
KINDS = ("nurture_thanks", "nurture_reminder", "nurture_followup", "nurture_call")
STEP_BADGE = {  # (badge type, label, card colour, priority)
    "nurture_thanks": ("growth", "Thank you", "growth", 45),
    "nurture_reminder": ("watch", "Due soon", "standard", 50),
    "nurture_followup": ("high", "Overdue", "standard", 62),
    "nurture_call": ("high", "Call", "standard", 66),
}


class NurtureError(Exception):
    """A problem the API shows to staff as a 400."""


# ---------------------------------------------------------------------------
# Workflow settings
# ---------------------------------------------------------------------------

def _legacy_steps(saved: dict) -> list[dict]:
    """The settings before steps could be added or removed: four fixed steps with on/off and days."""
    steps = [dict(s) for s in DEFAULT_STEPS]
    by_id = {s["id"]: s for s in steps}
    for sid, days_key, on_key in (("thanks", "thanks_after_days", "thanks_enabled"),
                                  ("reminder", "reminder_days_before", None),
                                  ("followup", "followup_days_after", "followup_enabled"),
                                  ("call", "call_days_after", "call_enabled")):
        if isinstance(saved.get(days_key), int):
            by_id[sid]["days"] = saved[days_key]
        if on_key and isinstance(saved.get(on_key), bool):
            by_id[sid]["enabled"] = saved[on_key]
    return steps


def workflow(tenant: Tenant) -> dict:
    """The clinic's steps and daily limit. `dormant_days` is the clinic-wide "Dormant after" setting: a client
    leaves the cycle when they count as dormant (see lapse_day), so Nurture has no lapse setting of its own."""
    saved = (tenant.settings or {}).get("nurture") or {}
    steps = saved["steps"] if isinstance(saved.get("steps"), list) else _legacy_steps(saved)
    return {"steps": [dict(s) for s in steps], "daily_limit": saved.get("daily_limit", DEFAULT_WORKFLOW["daily_limit"]),
            "dormant_days": int(tenant_setting(tenant, "dormant_days"))}


def lapse_day(cfg: dict, interval: int) -> int:
    """Days after the due date when the client leaves the cycle: when they count as dormant, as everywhere else in
    the app (no visit for the clinic's "Dormant after" days, or 1.5x the treatment's interval if longer), but never
    before the last step had its chance (its day plus the 3-day rest between messages)."""
    dormant = max(cfg["dormant_days"], math.ceil(1.5 * interval)) - interval
    last = max((step_offset(s) for s in due_steps(cfg)), default=0)
    return max(dormant, last + 4)


def step_offset(step: dict) -> int:
    """Where a due-date step sits, in days from the due date (before = negative)."""
    return -step["days"] if step["anchor"] == "before_due" else step["days"]


def due_steps(cfg: dict) -> list[dict]:
    """The enabled steps tied to the due date, in the order they happen."""
    return sorted((s for s in cfg["steps"] if s["enabled"] and s["anchor"] != "after_visit"), key=step_offset)


def visit_steps(cfg: dict) -> list[dict]:
    return sorted((s for s in cfg["steps"] if s["enabled"] and s["anchor"] == "after_visit"), key=lambda s: s["days"])


def step_kind(step: dict, cfg: dict) -> str:
    """The card kind, which sets the badge and how the AI writes: a call, a thank-you or check-in after the visit,
    the first message about the due date (reminder), or a later one (follow-up)."""
    if step["action"] == "call":
        return "nurture_call"
    if step["anchor"] == "after_visit":
        return "nurture_thanks"
    first = next((s for s in due_steps(cfg) if s["action"] == "message"), None)
    return "nurture_reminder" if first is None or first["id"] == step["id"] else "nurture_followup"


def _clean_step(raw: dict, used: set[str]) -> dict:
    if not isinstance(raw, dict):
        raise NurtureError("A step is not valid")
    name = str(raw.get("name") or "").strip()[:60]
    if not name:
        raise NurtureError("Every step needs a name")
    anchor, action = raw.get("anchor"), raw.get("action")
    if anchor not in ANCHORS or action not in STEP_ACTIONS:
        raise NurtureError(f"{name}: choose when it happens and what it does")
    days = raw.get("days")
    lo, hi = DAYS_LIMITS[anchor]
    if not isinstance(days, int) or isinstance(days, bool) or not lo <= days <= hi:
        raise NurtureError(f"{name}: days must be between {lo} and {hi}")
    sid = str(raw.get("id") or "").strip()[:40]
    if not sid or sid in used:
        sid = "s" + uuid.uuid4().hex[:8]
    used.add(sid)
    return {"id": sid, "name": name, "anchor": anchor, "days": days, "action": action,
            "enabled": bool(raw.get("enabled", True)), "instructions": str(raw.get("instructions") or "").strip()[:400]}


def save_workflow(db: Session, tenant: Tenant, values: dict) -> dict:
    cfg = workflow(tenant)
    for k, (lo, hi) in WORKFLOW_LIMITS.items():
        v = values.get(k)
        if v is None:
            continue
        if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
            raise NurtureError(f"{k.replace('_', ' ')} must be between {lo} and {hi}")
        cfg[k] = v
    if values.get("steps") is not None:
        raw = values["steps"]
        if not isinstance(raw, list) or len(raw) > MAX_STEPS:
            raise NurtureError(f"A workflow has at most {MAX_STEPS} steps")
        used: set[str] = set()
        cfg["steps"] = [_clean_step(s, used) for s in raw]
    seen: dict[int, str] = {}
    for s in due_steps(cfg):
        o = step_offset(s)
        if o in seen:
            raise NurtureError(f"{seen[o]} and {s['name']} are on the same day; move one of them")
        seen[o] = s["name"]
    merge_settings(db, tenant, {"nurture": {"steps": cfg["steps"], "daily_limit": cfg["daily_limit"]}})
    return cfg


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------

def _saved_mapping(db: Session, tenant_id: uuid.UUID, signature: str) -> dict | None:
    row = db.scalar(select(NurtureImport).where(NurtureImport.tenant_id == tenant_id, NurtureImport.signature == signature)
                    .order_by(NurtureImport.created_at.desc()).limit(1))
    return row.mapping if row else None


def preview_file(db: Session, tenant: Tenant, data: bytes, filename: str, sheet: str | None = None,
                 use_ai: bool = True) -> dict:
    """What we found in the file, and our best mapping. Nothing is saved."""
    try:
        table, sheets = importer.find_table(importer.read_file(data, filename), sheet)
    except ValueError as exc:
        raise NurtureError(str(exc)) from None
    signature = importer.header_signature(table.headers)
    mapping, source = table.mapping, "rules"
    saved = _saved_mapping(db, tenant.id, signature)
    if saved:
        mapping, source = importer.clean_mapping({**{k: h for k, h in table.mapping.items() if k not in saved}, **saved}, table.headers), "saved"
    elif use_ai:
        columns = importer.column_profile(table)
        ai = ai_agent.suggest_column_mapping(importer.FIELDS, columns, table.mapping) if columns else None
        if ai and importer.mapping_score(ai) >= importer.mapping_score(table.mapping) - 20:
            mapping, source = importer.clean_mapping(ai, table.headers), "ai"
    lang = tenant_lang(tenant)
    return {
        "sheet": table.sheet, "sheets": sheets, "header_row": table.header_row + 1, "headers": table.headers,
        "samples": table.samples(5), "rows": len(table.rows), "mapping": mapping, "mapping_source": source,
        "fields": importer.FIELDS, "missing": importer.missing_required(mapping),
        "date_order": importer.date_order(table.column(mapping.get("visit_date")), lang),
    }


@dataclass
class _Client:
    key: str
    first: str = ""
    last: str = ""
    email: str = ""
    phone: str = ""
    gender: str | None = None
    sms: bool | None = None
    email_ok: bool | None = None


def import_file(db: Session, tenant: Tenant, data: bytes, filename: str, *, sheet: str | None, mapping: dict,
                consent: bool, user_email: str, now: datetime | None = None) -> dict:
    """Save the clients and visits of the file, learn its services, and bring the journeys up to date."""
    now = now or datetime.now(timezone.utc)
    try:
        table, _ = importer.find_table(importer.read_file(data, filename), sheet)
    except ValueError as exc:
        raise NurtureError(str(exc)) from None
    mapping = importer.clean_mapping(mapping, table.headers)
    missing = importer.missing_required(mapping)
    if missing:
        raise NurtureError("Choose a column for: " + ", ".join(missing))
    tz = ZoneInfo(tenant.timezone or "UTC")
    col = {k: (table.headers.index(h) if h else None) for k, h in mapping.items()}
    get = lambda row, k: (row[col[k]].strip() if col.get(k) is not None and col[k] < len(row) else "")  # noqa: E731
    order = importer.date_order(table.column(mapping["visit_date"]), tenant_lang(tenant))
    booked_order = importer.date_order(table.column(mapping.get("booked_date")), tenant_lang(tenant))

    clients: dict[str, _Client] = {}
    visits: list[AppointmentDTO] = []
    services: dict[str, dict] = {}
    skipped: list[str] = []
    for i, row in enumerate(table.rows, start=table.header_row + 2):
        full = get(row, "full_name")
        first, last = get(row, "first_name"), get(row, "last_name")
        if not (first or last) and full:
            first, last = importer.split_name(full)
        email, phone = get(row, "email"), get(row, "phone")
        key = importer.client_key(get(row, "client_id"), email, phone, f"{first} {last}")
        service = get(row, "service")
        d, t = importer.parse_date(get(row, "visit_date"), order)
        if not key:
            skipped.append(f"row {i}: no client name, email or phone")
            continue
        if not service or d is None:
            skipped.append(f"row {i}: needs a service and a visit date")
            continue
        if t is None and mapping.get("visit_time"):
            t = importer.parse_time(get(row, "visit_time"))
        start = importer.to_utc(d, t, tz)
        c = clients.setdefault(key, _Client(key=key))
        c.first = c.first or importer.nice_first_name(first)
        c.last = c.last or last
        c.email = c.email or email
        c.phone = c.phone or phone
        c.gender = c.gender or patients.normalize_gender(get(row, "gender"))
        for attr, field in (("sms", "sms_opt_in"), ("email_ok", "email_opt_in")):
            v = importer.parse_bool(get(row, field)) if mapping.get(field) else None
            if v is not None:
                setattr(c, attr, v)
        bd, bt = importer.parse_date(get(row, "booked_date"), booked_order)
        visits.append(AppointmentDTO(
            external_id="h:" + hashlib.sha256(f"{key}|{start.isoformat()}|{service}".encode()).hexdigest()[:24],
            guest_external_id=key, service_name=service[:200], provider_name=(get(row, "provider") or None),
            service_category=get(row, "category")[:200] or None,
            start_at=start, booked_at=importer.to_utc(bd, bt, tz) if bd else None,
            status=importer.visit_status(get(row, "status"), start, now),
            price=importer.parse_money(get(row, "price")), invoice_external_id=None))
        skey = importer.norm(service)[:200]
        s = services.setdefault(skey, {"name": service[:300], "category": get(row, "category")[:300] or None, "visits": 0})
        s["visits"] += 1

    if not visits:
        raise NurtureError("No row could be read. Check the date and service columns." +
                           (f" First problem: {skipped[0]}" if skipped else ""))

    norm = Normalizer(db, tenant.id, SOURCE)
    for c in clients.values():
        existing = patients.find_patient_by_external(db, tenant.id, SOURCE, c.key)
        # No consent column: the tick box decides for new clients; known clients keep what they had.
        sms = c.sms if c.sms is not None else (consent or bool(existing and existing.sms_opt_in))
        mail = c.email_ok if c.email_ok is not None else (consent or bool(existing and existing.email_opt_in))
        norm.apply_one(CanonicalEvent.upsert(GuestDTO(
            external_id=c.key, first_name=c.first[:100], last_name=c.last[:100], email=c.email or None,
            phone=c.phone or None, sms_opt_in=sms, email_opt_in=mail, gender=c.gender)))
    for v in visits:
        norm.apply_one(CanonicalEvent.upsert(v))
    patients.recompute_stats(db, tenant.id, now=now, patient_ids=norm.touched)

    new_services = learn_services(db, tenant, services)
    journeys = refresh_journeys(db, tenant, now)
    stats = {"rows": len(table.rows), "clients": len(clients), "visits": len(visits), "skipped": len(skipped),
             "services": len(services), "new_services": new_services, "journeys": journeys}
    db.add(NurtureImport(tenant_id=tenant.id, filename=filename[:200], sheet=table.sheet[:200],
                         signature=importer.header_signature(table.headers), mapping=mapping,
                         options={"consent": consent, "date_order": order}, stats=stats, created_by=user_email))
    audit.record(db, tenant.id, "nurture_import",
                 f"Nurture import ({filename[:80]}): {len(clients)} clients, {len(visits)} visits, {len(skipped)} rows skipped"
                 + (" · clients' consent to messages confirmed by staff" if consent else ""),
                 status="sent", actor_type="user", actor_id=user_email, meta=stats)
    return {"stats": stats, "skipped": skipped[:20]}


def sync_from_visits(db: Session, tenant: Tenant, *, filename: str = "", stats: dict | None = None,
                     consent: bool = False, user_email: str = "", now: datetime | None = None) -> dict:
    """After any client file is imported (Settings, Dormant or Nurture: one upload for all), learn the services in
    the clinic's visits and rebuild every client's cycle. Creates no cards: "Find who to contact today" and the
    morning job do that."""
    seen: dict[str, dict] = {}
    for name, category, n in db.execute(
            select(patients.Appointment.service_name, patients.Appointment.service_category, func.count())
            .where(patients.Appointment.tenant_id == tenant.id, patients.Appointment.status == "closed",
                   patients.Appointment.service_name != "")
            .group_by(patients.Appointment.service_name, patients.Appointment.service_category)
            .order_by(func.count().desc())):
        s = seen.setdefault(importer.norm(name)[:200], {"name": name[:300], "category": None, "visits": 0})
        s["category"] = s["category"] or category  # the export's category names the treatment (most visits first)
        s["visits"] += n
    new_services = learn_services(db, tenant, seen, recount=True)
    journeys = refresh_journeys(db, tenant, now)
    out = {"services": len(seen), "new_services": new_services, "journeys": journeys}
    db.add(NurtureImport(tenant_id=tenant.id, filename=filename[:200], sheet="", signature="", mapping={},
                         options={"consent": consent}, stats={**(stats or {}), **out}, created_by=user_email))
    return out


# ---------------------------------------------------------------------------
# Services and intervals
# ---------------------------------------------------------------------------

def learn_services(db: Session, tenant: Tenant, seen: dict[str, dict], recount: bool = False) -> int:
    """Add services we have not seen, with the AI's interval (or the rule's). Count visits for all (added to the
    count, or replacing it when `recount` gives totals). Returns how many are new."""
    existing = {s.key: s for s in db.scalars(select(NurtureService).where(NurtureService.tenant_id == tenant.id))}
    new = []
    for key, s in seen.items():
        if key in existing:
            existing[key].visits = s["visits"] if recount else (existing[key].visits or 0) + s["visits"]
            if not existing[key].category and s.get("category"):
                existing[key].category = s["category"]
            continue
        days, why = intervals.rule_interval(s["name"], s.get("category"))
        row = NurtureService(tenant_id=tenant.id, key=key, name=s["name"], category=s.get("category"),
                             family=intervals.family_for(s["name"], s.get("category")), interval_days=days,
                             is_addon=intervals.is_addon(s["name"]), source="rule", reason=why, visits=s["visits"])
        db.add(row)
        new.append(row)
    db.flush()
    if new:
        _apply_ai(new, tenant_lang(tenant))
    return len(new)


def _apply_ai(rows: list[NurtureService], lang: str) -> int:
    advice = ai_agent.suggest_service_intervals([{"name": r.name, "category": r.category} for r in rows], lang)
    if not advice:
        return 0
    by_name = {a["name"]: a for a in advice}
    n = 0
    for r in rows:
        a = by_name.get(r.name)
        if a is None or r.source == "staff":
            continue
        r.interval_days, r.is_addon, r.family = a["interval_days"], a["is_addon"], a["family"] or r.family
        r.reason, r.source = a["reason"], "ai"
        if r.is_addon:
            r.interval_days = None
        n += 1
    return n


def suggest_again(db: Session, tenant: Tenant, now: datetime | None = None) -> dict:
    """Ask the AI again for every service staff did not change by hand."""
    rows = list(db.scalars(select(NurtureService).where(NurtureService.tenant_id == tenant.id,
                                                        NurtureService.source != "staff")))
    n = _apply_ai(rows, tenant_lang(tenant))
    db.flush()
    refresh_journeys(db, tenant, now)
    return {"updated": n, "ai": n > 0}


def list_services(db: Session, tenant_id: uuid.UUID) -> list[dict]:
    rows = db.scalars(select(NurtureService).where(NurtureService.tenant_id == tenant_id)
                      .order_by(NurtureService.family, NurtureService.visits.desc()))
    return [{"id": str(s.id), "name": s.name, "category": s.category, "family": s.family, "interval_days": s.interval_days,
             "is_addon": s.is_addon, "enabled": s.enabled, "source": s.source, "reason": s.reason, "visits": s.visits}
            for s in rows]


def update_service(db: Session, tenant: Tenant, service_id: uuid.UUID, values: dict) -> dict:
    s = db.get(NurtureService, service_id)
    if s is None or s.tenant_id != tenant.id:
        raise LookupError("service not found")
    if "interval_days" in values:
        v = values["interval_days"]
        if v is not None and not (isinstance(v, int) and 1 <= v <= 730):
            raise NurtureError("The interval must be between 1 and 730 days")
        s.interval_days = v
    if "family" in values:
        fam = (values["family"] or "").strip()[:200]
        if not fam:
            raise NurtureError("The family needs a name")
        s.family = fam
    for k in ("is_addon", "enabled"):
        if k in values and values[k] is not None:
            setattr(s, k, bool(values[k]))
    s.source = "staff"
    db.flush()
    refresh_journeys(db, tenant)
    return next(x for x in list_services(db, tenant.id) if x["id"] == str(s.id))


# ---------------------------------------------------------------------------
# Journeys
# ---------------------------------------------------------------------------

def stage_for(today: date, last_visit: date, due_on: date, next_appt: date | None, cfg: dict, paused: bool = False) -> str:
    if paused:
        return "paused"
    first_visit_step = next(iter(visit_steps(cfg)), None)
    just = (first_visit_step["days"] if first_visit_step else 1) + 2  # the same window as the first after-visit step
    if (today - last_visit).days <= just:
        return "thanks"
    if next_appt and next_appt >= today:
        return "rebooked"
    d = (today - due_on).days  # below zero: not due yet
    soon = max([7] + [-step_offset(s) for s in due_steps(cfg) if step_offset(s) < 0])
    if d < -soon:
        return "waiting"
    if d < 0:
        return "due_soon"
    if d < OVERDUE_AFTER:
        return "due"
    if d < lapse_day(cfg, (due_on - last_visit).days):
        return "overdue"
    return "lapsed"


def next_step(today: date, last_visit: date, due_on: date, next_appt: date | None, steps: dict, cfg: dict,
              paused: bool = False) -> str | None:
    """The id of the step to create today for this journey, or None. Steps after the visit run in their own window
    (their day and two more); steps tied to the due date run in order, stop on a booking, and never two messages
    within 3 days."""
    if paused:
        return None
    since = (today - last_visit).days
    last_step_day = max((date.fromisoformat(v["at"][:10]) for v in steps.values() if v.get("at")), default=None)
    rested = last_step_day is None or (today - last_step_day).days >= 3
    for s in visit_steps(cfg):
        if s["id"] not in steps and s["days"] <= since <= s["days"] + 2 and (rested or not steps):
            return s["id"]
    if next_appt and next_appt >= today:
        return None  # booked: nothing to remind
    d = (today - due_on).days
    if d >= lapse_day(cfg, (due_on - last_visit).days) or since < 2:
        return None
    for s in due_steps(cfg):
        if s["id"] in steps:
            continue
        return s["id"] if d >= step_offset(s) and rested else None
    return None


def refresh_journeys(db: Session, tenant: Tenant, now: datetime | None = None) -> int:
    """Rebuild where every client stands, from their visits. Keeps the steps of a cycle that is still running."""
    now = now or datetime.now(timezone.utc)
    tz = ZoneInfo(tenant.timezone or "UTC")
    today = now.astimezone(tz).date()
    cfg = workflow(tenant)
    svc = {s.key: s for s in db.scalars(select(NurtureService).where(NurtureService.tenant_id == tenant.id))}
    last: dict[tuple, tuple] = {}  # (patient, family) -> (start, service name, interval)
    next_appt: dict[uuid.UUID, datetime] = {}
    erased = select(patients.Patient.id).where(patients.Patient.tenant_id == tenant.id, patients.Patient.erased_at.is_not(None))
    for a in db.scalars(select(patients.Appointment).where(patients.Appointment.tenant_id == tenant.id,
                                                           patients.Appointment.patient_id.not_in(erased),
                                                           patients.Appointment.status.in_(("closed", "booked")))):
        if a.status == "booked" and a.start_at > now:
            if a.patient_id not in next_appt or a.start_at < next_appt[a.patient_id]:
                next_appt[a.patient_id] = a.start_at
            continue
        if a.status != "closed" or a.start_at > now:
            continue
        s = svc.get(importer.norm(a.service_name)[:200])
        if s is None or not s.enabled or s.is_addon or not s.interval_days:
            continue
        k = (a.patient_id, s.family)
        if k not in last or a.start_at > last[k][0]:
            last[k] = (a.start_at, a.service_name, s.interval_days)
    current = {(j.patient_id, j.family): j for j in db.scalars(
        select(NurtureJourney).where(NurtureJourney.tenant_id == tenant.id))}
    for k, j in current.items():
        if k not in last:  # service switched off or made an add-on, or the visit is no longer counted (not "Venu")
            _withdraw_open(db, j.steps)  # its unsent cards must not stay open on the Nurture page
            db.delete(j)
    for (pid, family), (start, service_name, interval) in last.items():
        j = current.get((pid, family))
        if j is None:
            j = NurtureJourney(tenant_id=tenant.id, patient_id=pid, family=family, steps={}, paused=False)
            db.add(j)
        elif j.last_visit_at != start:
            if j.last_visit_at and start > j.last_visit_at and j.steps:
                j.rebooked_at = start  # the reminders worked, or the client came back on their own
            _withdraw_open(db, j.steps)  # cards from the old cycle are out of date
            j.steps = {}
        j.service_name, j.last_visit_at, j.interval_days = service_name[:300], start, interval
        visit_day = start.astimezone(tz).date()
        j.due_on = visit_day + timedelta(days=interval)
        j.next_appt_at = next_appt.get(pid)
        nxt = j.next_appt_at.astimezone(tz).date() if j.next_appt_at else None
        j.stage = stage_for(today, visit_day, j.due_on, nxt, cfg, j.paused)
        if j.paused:
            _withdraw_open(db, j.steps)
        elif j.stage == "rebooked":  # booked: no need to ask them to book
            _withdraw_open(db, j.steps, tuple(s["id"] for s in cfg["steps"] if s["anchor"] != "after_visit"))
    db.flush()
    return len(last)


def _withdraw_open(db: Session, steps: dict | None, names: tuple[str, ...] | None = None) -> int:
    """Take the journey's cards that nobody approved yet off Today (paused, rebooked, or a new cycle began)."""
    ids = [uuid.UUID(v["action_id"]) for n, v in (steps or {}).items()
           if v.get("action_id") and (names is None or n in names)]
    if not ids:
        return 0
    rows = db.scalars(select(actions.Action).where(
        actions.Action.id.in_(ids), actions.Action.status.in_(("pending_ai", "awaiting_approval")))).all()
    for a in rows:
        actions.withdraw(db, a)
    return len(rows)


def set_paused(db: Session, tenant: Tenant, journey_id: uuid.UUID, paused: bool) -> None:
    j = db.get(NurtureJourney, journey_id)
    if j is None or j.tenant_id != tenant.id:
        raise LookupError("journey not found")
    j.paused = paused
    if not paused and j.steps:  # steps withdrawn by the pause were never sent: let them be made again
        ids = {n: uuid.UUID(v["action_id"]) for n, v in j.steps.items() if v.get("action_id")}
        gone = set(db.scalars(select(actions.Action.id).where(
            actions.Action.id.in_(list(ids.values())), actions.Action.status == "withdrawn"))) if ids else set()
        j.steps = {n: v for n, v in j.steps.items() if ids.get(n) not in gone}
    db.flush()
    refresh_journeys(db, tenant)


# ---------------------------------------------------------------------------
# Running the steps
# ---------------------------------------------------------------------------

def _context(kind: str, j: NurtureJourney, today: date, tz: ZoneInfo, no_consent: bool = False) -> str:
    visit = j.last_visit_at.astimezone(tz).date().isoformat()
    late = (today - j.due_on).days
    if kind == "nurture_thanks":
        return f"{j.service_name} · visited {visit} · next due {j.due_on.isoformat()}"
    if no_consent:
        return f"{j.family} · due {j.due_on.isoformat()} · no consent for messages: call to rebook"
    if kind == "nurture_reminder" or late <= 0:
        return f"{j.family} · due {j.due_on.isoformat()} · every {j.interval_days} days"
    sent = [v for k, v in (j.steps or {}).items()  # records from before custom steps have no "message" flag
            if v.get("at") and not v.get("skipped") and v.get("message", k != "call")]
    if kind == "nurture_followup" and sent:
        return f"{j.family} · overdue by {late} days · reminder sent {max(v['at'] for v in sent)[:10]}"
    return f"{j.family} · overdue by {late} days · no booking after {len(sent)} messages"


def run_nurture(db: Session, tenant: Tenant, now: datetime | None = None, limit: int | None = None,
                only: uuid.UUID | None = None) -> list[uuid.UUID]:
    """Bring the journeys up to date and create today's steps. Returns new action ids (caller commits, then asks
    the AI for drafts). At most one step per client per run, and at most the daily limit. `only`: one journey, for the
    card's Prepare button (the daily limit does not apply to it)."""
    now = now or datetime.now(timezone.utc)
    refresh_journeys(db, tenant, now)
    cfg = workflow(tenant)
    by_id = {s["id"]: s for s in cfg["steps"]}
    tz = ZoneInfo(tenant.timezone or "UTC")
    today = now.astimezone(tz).date()
    todo = []
    q = select(NurtureJourney).where(NurtureJourney.tenant_id == tenant.id, NurtureJourney.paused.is_(False))
    if only is not None:
        q = q.where(NurtureJourney.id == only)
    for j in db.scalars(q):
        nxt = j.next_appt_at.astimezone(tz).date() if j.next_appt_at else None
        sid = next_step(today, j.last_visit_at.astimezone(tz).date(), j.due_on, nxt, j.steps or {}, cfg)
        if only is not None:  # the card's button: today's step, else the next one, early; one open card at a time
            ids = [uuid.UUID(v["action_id"]) for v in (j.steps or {}).values() if v.get("action_id")]
            waiting = ids and db.scalar(select(func.count()).select_from(actions.Action).where(
                actions.Action.id.in_(ids), actions.Action.status.in_(OPEN)))
            sid = None if waiting else step_to_prepare(j, patients.get_patient(db, tenant.id, j.patient_id), cfg, today, tz)
        if sid:
            todo.append((KINDS.index(step_kind(by_id[sid], cfg)), j.due_on, sid, j))
    todo.sort(key=lambda x: (x[0], x[1]))
    cap = 1 if only is not None else limit or cfg["daily_limit"]
    created: list[uuid.UUID] = []
    done_patients: set[uuid.UUID] = patients.suppressed_patients(db, tenant.id, now)
    by_patient: dict[uuid.UUID, list[NurtureJourney]] = defaultdict(list)
    for _o, _d, _s, j in todo:
        by_patient[j.patient_id].append(j)
    for _order, _due, sid, j in todo:
        if len(created) >= cap:
            break
        if j.patient_id in done_patients:
            continue
        patient = patients.get_patient(db, tenant.id, j.patient_id)
        if patient is None:
            continue
        step, no_consent = by_id[sid], False
        if step["action"] == "message" and actions.choose_channel(patient) == "call":
            # No consent for texts or emails: no message steps, and one call from the front desk instead.
            skip = {"at": now.isoformat(), "skipped": "no consent"}
            if step["anchor"] == "after_visit":
                j.steps = {**(j.steps or {}), sid: skip}
                continue
            j.steps = {**{s["id"]: skip for s in due_steps(cfg) if s["action"] == "message"}, **(j.steps or {})}
            call = next((s for s in due_steps(cfg) if s["action"] == "call" and s["id"] not in j.steps), None)
            if call is None:
                continue  # the workflow has no call step: nothing we may do for this client
            step, sid, no_consent = call, call["id"], True
        kind = step_kind(step, cfg)
        badge, label, variant, priority = STEP_BADGE[kind]
        meta = {"step": sid, "step_name": step["name"], "treatment": j.family, "service": j.service_name,
                "last_visit": j.last_visit_at.astimezone(tz).date().isoformat(), "due_on": j.due_on.isoformat(),
                "days_until_due": (j.due_on - today).days, "journey_id": str(j.id)}
        if step.get("instructions"):
            meta["instructions"] = step["instructions"]
        a = actions.create_action(db, patient, kind, source="nurture", priority=priority, badge_type=badge,
                                  badge_label=label, variant=variant, context=_context(kind, j, today, tz, no_consent),
                                  channel="call" if kind == "nurture_call" else None, meta=meta)
        if a is None:
            continue  # an open card of this kind exists for this client
        mark = {"action_id": str(a.id), "at": now.isoformat(), "name": step["name"],
                "message": step["action"] == "message"}
        j.steps = {**(j.steps or {}), sid: mark}
        if step["anchor"] == "after_visit":  # one message per visit and step, even when the visit had two families
            visit_day = j.last_visit_at.astimezone(tz).date()
            for other in by_patient[j.patient_id]:
                if other is not j and other.last_visit_at.astimezone(tz).date() == visit_day:
                    other.steps = {**(other.steps or {}), sid: mark}
        created.append(a.id)
        done_patients.add(j.patient_id)
    db.flush()
    if created:
        audit.record(db, tenant.id, "nurture_run", f"Nurture: {len(created)} new steps for staff to approve",
                     status="queued", meta={"created": len(created)})
    return created


# ---------------------------------------------------------------------------
# Page data
# ---------------------------------------------------------------------------

STAGES = ("thanks", "due_soon", "due", "overdue", "waiting", "rebooked", "lapsed", "paused")


OPEN = ("pending_ai", "awaiting_approval")


def upcoming_step(j: NurtureJourney, p, cfg: dict, today: date, tz: ZoneInfo) -> str | None:
    """The step run_nurture would create today for this client, after its consent rule: a client without consent for
    texts or emails gets the call step instead of a message, and no thank-you."""
    nxt = j.next_appt_at.astimezone(tz).date() if j.next_appt_at else None
    sid = next_step(today, j.last_visit_at.astimezone(tz).date(), j.due_on, nxt, j.steps or {}, cfg, j.paused)
    by_id = {s["id"]: s for s in cfg["steps"]}
    if sid and p is not None and actions.choose_channel(p) == "call" and by_id[sid]["action"] == "message":
        call = next((s for s in due_steps(cfg) if s["action"] == "call" and s["id"] not in (j.steps or {})), None)
        sid = None if by_id[sid]["anchor"] == "after_visit" or call is None else call["id"]
    return sid


def step_to_prepare(j: NurtureJourney, p, cfg: dict, today: date, tz: ZoneInfo) -> str | None:
    """What the card's Prepare button makes: today's step, else the client's next step ahead of its day. Staff choose
    to send early, so neither the daily limit nor the 3-day gap applies. Never for a paused or lapsed cycle, never a
    thank-you weeks after the visit, never a reminder once the client has booked, and the consent rule still holds."""
    if j.paused or j.stage == "lapsed":
        return None
    sid = upcoming_step(j, p, cfg, today, tz)
    if sid:
        return sid
    done = j.steps or {}
    since = (today - j.last_visit_at.astimezone(tz).date()).days
    booked = j.next_appt_at is not None and j.next_appt_at.astimezone(tz).date() >= today
    no_consent = p is not None and actions.choose_channel(p) == "call"
    ahead = [s for s in visit_steps(cfg) if s["id"] not in done and since <= s["days"] + 7]
    if not booked:
        ahead += [s for s in due_steps(cfg) if s["id"] not in done]
    return next((s["id"] for s in ahead if not (no_consent and s["action"] == "message")), None)


def todo_today(db: Session, tenant: Tenant, now: datetime | None = None) -> set[uuid.UUID]:
    """The journeys that need staff today: a draft or call waiting, or a step to prepare today."""
    now = now or datetime.now(timezone.utc)
    tz = ZoneInfo(tenant.timezone or "UTC")
    today = now.astimezone(tz).date()
    cfg = workflow(tenant)
    journeys = list(db.scalars(select(NurtureJourney).where(NurtureJourney.tenant_id == tenant.id,
                                                            NurtureJourney.paused.is_(False))))
    ids = [uuid.UUID(v["action_id"]) for j in journeys for v in (j.steps or {}).values() if v.get("action_id")]
    open_ids = set(db.scalars(select(actions.Action.id).where(actions.Action.id.in_(ids),
                                                              actions.Action.status.in_(OPEN)))) if ids else set()
    people = patients.get_patients(db, tenant.id, list({j.patient_id for j in journeys}))
    out = set()
    for j in journeys:
        waiting = any(v.get("action_id") and uuid.UUID(v["action_id"]) in open_ids for v in (j.steps or {}).values())
        if waiting or upcoming_step(j, people.get(j.patient_id), cfg, today, tz):
            out.add(j.id)
    return out


def overview(db: Session, tenant: Tenant, stage: str | None = None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    tz = ZoneInfo(tenant.timezone or "UTC")
    today = now.astimezone(tz).date()
    counts = dict(db.execute(select(NurtureJourney.stage, func.count()).where(NurtureJourney.tenant_id == tenant.id)
                             .group_by(NurtureJourney.stage)).all())
    todo = todo_today(db, tenant, now)
    q = select(NurtureJourney).where(NurtureJourney.tenant_id == tenant.id)
    if stage == "today":
        q = q.where(NurtureJourney.id.in_(todo)) if todo else q.where(False)
    elif stage == "action":
        q = q.where(NurtureJourney.stage.in_(("thanks", "due_soon", "due", "overdue")))
    elif stage:
        q = q.where(NurtureJourney.stage == stage)
    journeys = list(db.scalars(q.order_by(NurtureJourney.due_on).limit(500)))
    people = patients.get_patients(db, tenant.id, list({j.patient_id for j in journeys}))
    action_ids = [uuid.UUID(v["action_id"]) for j in journeys for v in (j.steps or {}).values() if v.get("action_id")]
    acts = {a.id: a for a in db.scalars(select(actions.Action).where(actions.Action.id.in_(action_ids)))} if action_ids else {}
    cfg = workflow(tenant)
    names = {s["id"]: s["name"] for s in cfg["steps"]}
    plan = [{"id": s["id"], "name": s["name"], "action": s["action"]} for s in visit_steps(cfg) + due_steps(cfg)]
    rows = []
    for j in journeys:
        p = people.get(j.patient_id)
        steps = []
        recorded = j.steps or {}
        order = [s["id"] for s in cfg["steps"]] + [k for k in recorded if k not in names]  # removed steps keep their history
        for sid in order:
            s = recorded.get(sid)
            a = acts.get(uuid.UUID(s["action_id"])) if s and s.get("action_id") else None
            if s:
                steps.append({"step": sid, "name": s.get("name") or names.get(sid) or sid, "at": s["at"][:10],
                              "action_id": s.get("action_id"),
                              "status": a.status if a else ("skipped" if s.get("skipped") else "unknown"),
                              "channel": a.channel if a else None,
                              "draft": (a.draft_body if a else None), "subject": (a.draft_subject if a else None),
                              "made": (actions.how_made(a, a.channel) if a else None),
                              "takes_feedback": bool(a) and actions.takes_feedback(a),
                              "script": (a.call_script if a else None),
                              "outcome": (a.call_outcome if a else None), "attempts": (a.attempts if a else 0),
                              "note": ((a.meta or {}).get("call_note") if a else None)})
        visit_day = j.last_visit_at.astimezone(tz).date()
        nxt = j.next_appt_at.astimezone(tz).date() if j.next_appt_at else None
        upcoming = upcoming_step(j, p, cfg, today, tz)
        no_consent = bool(p) and actions.choose_channel(p) == "call"
        rows.append({
            "id": str(j.id), "patient_id": str(j.patient_id), "name": p.full_name if p else "Patient",
            "contact": {"sms": bool(p and p.phone and p.sms_opt_in and not p.sms_opted_out_at),
                        "email": bool(p and p.email and p.email_opt_in), "phone": bool(p and p.phone)},
            "family": j.family, "service": j.service_name, "last_visit": visit_day.isoformat(),
            "interval_days": j.interval_days, "due_on": j.due_on.isoformat(), "days_until_due": (j.due_on - today).days,
            "next_appt": nxt.isoformat() if nxt else None, "stage": j.stage, "paused": j.paused,
            "steps": steps, "next_step": upcoming, "next_step_name": names.get(upcoming) if upcoming else None,
            "no_consent": no_consent,
            "prepare_step": step_to_prepare(j, p, cfg, today, tz) if not any(s["status"] in OPEN for s in steps) else None,
        })
    month_ago = now - timedelta(days=30)
    rebooked_30 = db.scalar(select(func.count()).select_from(NurtureJourney).where(
        NurtureJourney.tenant_id == tenant.id, NurtureJourney.rebooked_at >= month_ago)) or 0
    waiting = db.scalar(select(func.count()).select_from(actions.Action).where(
        actions.Action.tenant_id == tenant.id, actions.Action.kind.in_(KINDS),
        actions.Action.status.in_(("pending_ai", "awaiting_approval")))) or 0
    last_import = db.scalar(select(NurtureImport).where(NurtureImport.tenant_id == tenant.id)
                            .order_by(NurtureImport.created_at.desc()).limit(1))
    ready = sum(1 for r in rows if r["next_step"]) if stage in (None, "action") else None
    return {
        "metrics": {
            "active": sum(v for k, v in counts.items() if k not in ("lapsed", "paused")),
            "due_7d": counts.get("due_soon", 0), "overdue": counts.get("due", 0) + counts.get("overdue", 0),
            "rebooked_30d": rebooked_30, "waiting_approval": waiting, "ready_today": ready,
        },
        "counts": {**{s: counts.get(s, 0) for s in STAGES}, "today": len(todo)},
        "rows": rows, "workflow": cfg, "plan": plan,
        "last_import": {"filename": last_import.filename, "at": last_import.created_at.isoformat(),
                        "stats": last_import.stats} if last_import else None,
    }


def erase_patient(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> None:
    for j in db.scalars(select(NurtureJourney).where(NurtureJourney.tenant_id == tenant_id,
                                                     NurtureJourney.patient_id == patient_id)):
        db.delete(j)
    db.flush()


def export_patient(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> list[dict]:
    return [{"treatment": j.service_name or j.family, "last_visit_at": j.last_visit_at, "due_on": j.due_on}
            for j in db.scalars(select(NurtureJourney).where(NurtureJourney.tenant_id == tenant_id,
                                                             NurtureJourney.patient_id == patient_id))]
