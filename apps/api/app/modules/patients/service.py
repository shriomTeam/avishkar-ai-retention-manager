import re
import statistics
import unicodedata
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, or_, select, update
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session

from app.core.db import Base
from app.modules import audit
from app.modules.patients import consent
from app.modules.patients.models import (
    Appointment,
    CatalogService,
    InventoryItem,
    Patient,
    PatientPackage,
    Sale,
    StaffMember,
    Suppression,
)

REVENUE_STATUSES = ("closed", "refunded")
LOOKUP = object()  # upsert_*(row=LOOKUP): the caller has not loaded the row, so look it up


@dataclass
class Features:
    """Inputs for the rule engine. Plain data so the rules stay pure and easy to test."""

    patient_id: uuid.UUID
    visit_count: int
    days_since_last_visit: int | None
    cadence_days: int | None
    consecutive_misses: int
    spend_recent_180: Decimal
    spend_prior_180: Decimal
    has_future_appt: bool
    ltv: Decimal
    main_treatment: str | None
    expiring_package_name: str | None = None
    expiring_package_days: int | None = None
    expiring_package_sessions: int = 0
    has_active_membership: bool = False
    visits_12m: int = 0
    days_to_next_appt: int | None = None


def normalize_us_phone(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return f"+1{digits}" if len(digits) == 10 else None


def normalize_phone(raw: str | None) -> str | None:
    """E.164 for what we can be sure of: US 10-digit numbers, numbers written with + or 00 and a country code
    (for example +33 7 50 19 92 97), and French local numbers (07 50 19 92 97). Anything else is None."""
    if not raw:
        return None
    s = re.sub(r"\(0\)", "", str(raw).strip())  # "+33 (0)7 50 ..."
    digits = "".join(ch for ch in s if ch.isdigit())
    if s.startswith("+") or s.startswith("00"):
        digits = digits[2:] if s.startswith("00") else digits
        return f"+{digits}" if 8 <= len(digits) <= 15 else None
    if len(digits) == 10 and digits.startswith("0"):  # US numbers never start with 0
        return f"+33{digits[1:]}"
    return normalize_us_phone(s)


# +1 is shared by the US, Canada and the Caribbean. These are the area codes of the others; every other one counts as US.
# https://nanpa.com (Canada: https://cnac.ca/area_code_maps/canadian_area_codes.htm)
_NOT_US = {
    # Canada
    "204", "226", "236", "249", "250", "257", "263", "289", "306", "343", "354", "365", "367", "368", "382", "387", "403", "416",
    "418", "428", "431", "437", "438", "450", "460", "468", "474", "506", "514", "519", "537", "548", "568", "579", "581", "584",
    "587", "604", "613", "639", "647", "672", "683", "705", "709", "742", "753", "778", "780", "782", "807", "819", "825", "867",
    "873", "879", "902", "905", "942",
    # the Caribbean and Bermuda. Puerto Rico, the US Virgin Islands, Guam and the like are US
    "242", "246", "264", "268", "284", "345", "441", "473", "649", "658", "664", "721", "758", "767", "784", "809", "829", "849",
    "868", "869", "876",
}


def is_us_number(phone: str | None) -> bool:
    """A US mobile, for rules that hold for the US only. An area code we do not know counts as US."""
    return bool(phone) and phone.startswith("+1") and phone[2:5] not in _NOT_US


_GENDER = {"f": {"f", "femme", "female", "woman", "feminin", "fille", "mme", "mlle", "mrs", "ms", "miss", "madame", "mademoiselle"},
           "m": {"m", "h", "homme", "male", "man", "masculin", "mr", "monsieur"}}


def normalize_gender(raw: str | None) -> str | None:
    """"Femme" -> "f", "Mr" -> "m". None for anything else: it is never guessed."""
    text = unicodedata.normalize("NFKD", raw or "").encode("ascii", "ignore").decode().lower().strip(" .")
    return next((g for g, words in _GENDER.items() if text in words), None)


BOOKING_CHANNELS = ("whatsapp", "telephone", "planity", "unknown")
_CHANNEL_WORDS = {"whatsapp": "whatsapp", "wa": "whatsapp", "planity": "planity", "telephone": "telephone",
                  "tel": "telephone", "phone": "telephone", "appel": "telephone", "appeltelephonique": "telephone",
                  "partelephone": "telephone"}


def normalize_booking_channel(raw: str | None) -> str | None:
    """"Téléphone" -> "telephone". None for anything else: staff pick it, it is never guessed."""
    text = unicodedata.normalize("NFKD", raw or "").encode("ascii", "ignore").decode().lower()
    return _CHANNEL_WORDS.get("".join(ch for ch in text if ch.isalnum()))


def set_booking_channel(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID, appointment_id: uuid.UUID,
                        channel: str, user_email: str) -> None:
    """Staff say how a booking was made."""
    if channel not in BOOKING_CHANNELS:
        raise ValueError("Unknown booking channel")
    a = db.get(Appointment, appointment_id)
    if a is None or a.tenant_id != tenant_id or a.patient_id != patient_id:
        raise LookupError("appointment not found")
    if a.booking_channel == channel:
        return
    audit.record(db, tenant_id, "booking_channel_set", f"Booking channel set to {channel}", actor_type="user",
                 actor_id=user_email, patient_id=patient_id,
                 meta={"appointment_id": str(a.id), "from": a.booking_channel, "to": channel})
    a.booking_channel, a.booking_channel_by = channel, "staff"
    db.flush()


# ---------- writes used by sync ----------

def load_by_external(db: Session, model: type[Base], tenant_id: uuid.UUID, source: str, external_ids) -> dict:
    """{external id: row} for those that exist, read 1,000 at a time. For imports of many rows."""
    ids, out = list(external_ids), {}
    for i in range(0, len(ids), 1000):
        for row in db.scalars(select(model).where(
                model.tenant_id == tenant_id, model.source == source, model.external_id.in_(ids[i:i + 1000]))):
            out[row.external_id] = row
    return out


def upsert_patient(db: Session, tenant_id: uuid.UUID, source: str, external_id: str, *, row=LOOKUP, **fields) -> Patient:
    p = find_patient_by_external(db, tenant_id, source, external_id) if row is LOOKUP else row
    if p is None:
        p = Patient(tenant_id=tenant_id, source=source, external_id=external_id)
        db.add(p)
    before = consent.flags(p)
    for k, v in fields.items():
        # A patient who texted STOP stays opted out even if the PMS flag is stale.
        if k == "sms_opt_in" and p.sms_opted_out_at is not None:
            v = False
        # Same for a patient who unsubscribed from email: only they can opt back in, never an import or a sync.
        if k == "email_opt_in" and p.email_opted_out_at is not None:
            v = False
        if k == "whatsapp_opt_in" and p.whatsapp_opted_out_at is not None:
            v = False
        setattr(p, k, v)
    db.flush()
    consent.sync_record(db, p, before)
    return p


def known_external_ids(db: Session, tenant_id: uuid.UUID, source: str) -> set[str]:
    """Ids of the patients a source already has, to tell new clients from known ones after an import."""
    return set(db.scalars(select(Patient.external_id).where(Patient.tenant_id == tenant_id, Patient.source == source)))


def grant_consent(db: Session, tenant_id: uuid.UUID, patient_ids: set[uuid.UUID], fields: list[str]) -> int:
    """Record that staff confirmed these patients agreed to messages (an import whose file has no consent column).
    Never overrides a STOP or an unsubscribe. Returns how many patients changed."""
    changed = 0
    if not patient_ids:
        return 0
    for p in db.scalars(select(Patient).where(Patient.tenant_id == tenant_id, Patient.id.in_(patient_ids))):
        for f in fields:
            channel = "sms" if f == "sms_opt_in" else "email"
            address_field, _, out_at = consent.FIELDS[channel]
            if (getattr(p, out_at) is None and not getattr(p, f)
                    and not consent.listed(db, tenant_id, channel, getattr(p, address_field))):
                setattr(p, f, True)
                consent.record(db, tenant_id, p.id, channel, True, "staff_confirmed")
                changed += 1
    db.flush()
    return changed


def upsert_appointment(db: Session, tenant_id: uuid.UUID, source: str, external_id: str, *, row=LOOKUP,
                       **fields) -> Appointment:
    a = find_appointment_by_external(db, tenant_id, source, external_id) if row is LOOKUP else row
    if a is None:
        a = Appointment(tenant_id=tenant_id, source=source, external_id=external_id, first_seen_at=datetime.now(timezone.utc))
        db.add(a)
    for k, v in fields.items():
        setattr(a, k, v)
    db.flush()
    return a


def upsert_package(db: Session, tenant_id: uuid.UUID, source: str, external_id: str, **fields) -> PatientPackage:
    pk = db.scalar(select(PatientPackage).where(
        PatientPackage.tenant_id == tenant_id, PatientPackage.source == source,
        PatientPackage.external_id == external_id))
    if pk is None:
        pk = PatientPackage(tenant_id=tenant_id, source=source, external_id=external_id)
        db.add(pk)
    for k, v in fields.items():
        setattr(pk, k, v)
    db.flush()
    return pk


def upsert_record(db: Session, model: type[Base], tenant_id: uuid.UUID, source: str, external_id: str, **fields):
    """Generic upsert by (tenant, source, external_id) for the canonical tables."""
    row = db.scalar(select(model).where(
        model.tenant_id == tenant_id, model.source == source, model.external_id == external_id))
    if row is None:
        row = model(tenant_id=tenant_id, source=source, external_id=external_id)
        db.add(row)
    for k, v in fields.items():
        setattr(row, k, v)
    db.flush()
    return row


def upsert_sale(db: Session, tenant_id: uuid.UUID, source: str, external_id: str, **fields) -> Sale:
    return upsert_record(db, Sale, tenant_id, source, external_id, **fields)


def upsert_staff(db: Session, tenant_id: uuid.UUID, source: str, external_id: str, **fields) -> StaffMember:
    return upsert_record(db, StaffMember, tenant_id, source, external_id, **fields)


def upsert_service(db: Session, tenant_id: uuid.UUID, source: str, external_id: str, **fields) -> CatalogService:
    return upsert_record(db, CatalogService, tenant_id, source, external_id, **fields)


def upsert_inventory(db: Session, tenant_id: uuid.UUID, source: str, external_id: str, **fields) -> InventoryItem:
    return upsert_record(db, InventoryItem, tenant_id, source, external_id, **fields)


def find_appointment_by_external(db: Session, tenant_id: uuid.UUID, source: str, external_id: str) -> Appointment | None:
    return db.scalar(select(Appointment).where(
        Appointment.tenant_id == tenant_id, Appointment.source == source, Appointment.external_id == external_id))


def deactivate_record(db: Session, entity: str, tenant_id: uuid.UUID, source: str, external_id: str) -> bool:
    """A platform deleted something. History stays; the row is marked inactive or cancelled."""
    model, field_values = {
        "appointment": (Appointment, {"status": "cancelled"}),
        "package": (PatientPackage, {"active": False}),
        "staff": (StaffMember, {"active": False}),
        "service": (CatalogService, {"active": False}),
        "sale": (Sale, {"status": "void"}),
    }.get(entity, (None, None))
    if model is None:
        return False  # clients are never deleted from history: retention needs them
    res = db.execute(update(model).where(model.tenant_id == tenant_id, model.source == source,
                                         model.external_id == external_id).values(**field_values))
    return res.rowcount > 0


def mark_sms_opted_out(db: Session, patient_id: uuid.UUID, source: str = "reply") -> None:
    if p := db.get(Patient, patient_id):
        consent.opt_out(db, p.tenant_id, "sms", p.phone, source, p)


def mark_sms_opted_in(db: Session, patient_id: uuid.UUID, source: str = "reply") -> None:
    if p := db.get(Patient, patient_id):
        consent.opt_in(db, p, "sms", source)


def mark_whatsapp(db: Session, patient_id: uuid.UUID, *, opted_in: bool, source: str = "reply") -> None:
    """The patient wrote STOP or START to the clinic on WhatsApp. Their consent to texts stays as it is."""
    p = db.get(Patient, patient_id)
    if p and opted_in:
        consent.opt_in(db, p, "whatsapp", source)
    elif p:
        consent.opt_out(db, p.tenant_id, "whatsapp", p.phone, source, p)


def whatsapp_offers_stopped(db: Session, patient: Patient) -> datetime | None:
    """Since when this person gets no WhatsApp marketing, or None."""
    entry = consent.listed(db, patient.tenant_id, consent.WA_OFFERS, patient.phone)
    return entry.created_at if entry else None


def stop_whatsapp_offers(db: Session, patient_id: uuid.UUID, source: str) -> bool:
    p = db.get(Patient, patient_id)
    return consent.stop_offers(db, p, source) if p else False


def allow_whatsapp_offers(db: Session, patient: Patient, source: str) -> bool:
    return consent.allow_offers(db, patient, source)


def record_whatsapp_consent(db: Session, patient: Patient, source: str) -> bool:
    """Staff write down that the patient agreed to WhatsApp messages. False when the patient has said stop there."""
    return consent.agree(db, patient, "whatsapp", source)


def _sales_by_patient(db: Session, tenant_id: uuid.UUID, patient_ids=None) -> dict[uuid.UUID, list[Sale]]:
    stmt = select(Sale).where(Sale.tenant_id == tenant_id, Sale.patient_id.is_not(None),
                              Sale.status.in_(REVENUE_STATUSES))
    if patient_ids is not None:
        stmt = stmt.where(Sale.patient_id.in_(patient_ids))
    out: dict[uuid.UUID, list[Sale]] = defaultdict(list)
    for s in db.scalars(stmt):
        out[s.patient_id].append(s)
    return out


def recompute_stats(db: Session, tenant_id: uuid.UUID, now: datetime | None = None,
                    patient_ids: set[uuid.UUID] | None = None) -> int:
    """Refresh visit_count, last_visit_at, ltv, cadence and the like from appointments (and sales).

    `patient_ids` limits the work to some patients (webhooks change a few at a time).
    """
    now = now or datetime.now(timezone.utc)
    ids = list(patient_ids) if patient_ids is not None else None
    if ids is not None and not ids:
        return 0
    appt_stmt = select(Appointment).where(Appointment.tenant_id == tenant_id).order_by(Appointment.start_at)
    pat_stmt = select(Patient).where(Patient.tenant_id == tenant_id)
    if ids is not None:
        appt_stmt = appt_stmt.where(Appointment.patient_id.in_(ids))
        pat_stmt = pat_stmt.where(Patient.id.in_(ids))
    by_patient: dict[uuid.UUID, list[Appointment]] = defaultdict(list)
    for a in db.scalars(appt_stmt):
        by_patient[a.patient_id].append(a)
    sales = _sales_by_patient(db, tenant_id, ids)
    count = 0
    for p in db.scalars(pat_stmt):
        appts = by_patient.get(p.id, [])
        closed = [a for a in appts if a.status == "closed" and a.start_at <= now]
        future = [a for a in appts if a.status == "booked" and a.start_at > now]
        p.visit_count = len(closed)
        p.last_visit_at = closed[-1].start_at if closed else None
        p.next_appt_at = min((a.start_at for a in future), default=None)
        if sales.get(p.id):  # invoices are the real revenue; appointment prices are list prices
            p.ltv = sum((s.total for s in sales[p.id] if s.sold_at <= now), Decimal(0))
        else:
            p.ltv = sum((a.price or Decimal(0) for a in closed), Decimal(0))
        p.main_treatment = _mode([a.service_name for a in closed if a.service_name])
        p.primary_provider = _mode([a.provider_name for a in closed if a.provider_name])
        gaps = [(b.start_at - a.start_at).days for a, b in zip(closed, closed[1:], strict=False)]
        gaps = [g for g in gaps if g > 0][-6:]
        p.cadence_days = int(statistics.median(gaps)) if gaps else None
        count += 1
    db.flush()
    return count


def _mode(values: list[str]) -> str | None:
    return Counter(values).most_common(1)[0][0] if values else None


# ---------- reads used by rules ----------

def iter_features(db: Session, tenant_id: uuid.UUID, now: datetime | None = None) -> list[Features]:
    now = now or datetime.now(timezone.utc)
    appts: dict[uuid.UUID, list[Appointment]] = defaultdict(list)
    for a in db.scalars(select(Appointment).where(Appointment.tenant_id == tenant_id).order_by(Appointment.start_at)):
        appts[a.patient_id].append(a)
    pkgs: dict[uuid.UUID, list[PatientPackage]] = defaultdict(list)
    for pk in db.scalars(select(PatientPackage).where(PatientPackage.tenant_id == tenant_id, PatientPackage.active.is_(True))):
        pkgs[pk.patient_id].append(pk)

    sales = _sales_by_patient(db, tenant_id)

    out: list[Features] = []
    for p in db.scalars(select(Patient).where(Patient.tenant_id == tenant_id, Patient.anonymised_at.is_(None))):
        past = [a for a in appts.get(p.id, []) if a.start_at <= now]
        misses = 0
        for a in reversed(past):  # newest first: count the unbroken run of no-shows and cancellations
            if a.status in ("no_show", "cancelled"):
                misses += 1
            elif a.status == "closed":
                break
        closed = [a for a in past if a.status == "closed"]
        spend = [(s.sold_at, s.total) for s in sales[p.id]] if sales.get(p.id) \
            else [(a.start_at, a.price or Decimal(0)) for a in closed]
        recent = sum((v for t, v in spend if now - timedelta(days=180) < t <= now), Decimal(0))
        prior = sum((v for t, v in spend if now - timedelta(days=360) < t <= now - timedelta(days=180)), Decimal(0))
        f = Features(
            patient_id=p.id, visit_count=p.visit_count,
            days_since_last_visit=(now - p.last_visit_at).days if p.last_visit_at else None,
            cadence_days=p.cadence_days, consecutive_misses=misses,
            spend_recent_180=recent, spend_prior_180=prior,
            has_future_appt=p.next_appt_at is not None, ltv=p.ltv, main_treatment=p.main_treatment,
            visits_12m=sum(1 for a in closed if a.start_at > now - timedelta(days=365)),
            days_to_next_appt=(p.next_appt_at - now).days if p.next_appt_at else None,
        )
        best = None
        for pk in pkgs.get(p.id, []):
            if pk.kind == "membership":
                f.has_active_membership = True
            if pk.kind == "package" and pk.sessions_remaining > 0 and pk.expires_at and pk.expires_at > now:
                if best is None or pk.expires_at < best.expires_at:
                    best = pk
        if best:
            f.expiring_package_name = best.name
            f.expiring_package_days = (best.expires_at - now).days
            f.expiring_package_sessions = best.sessions_remaining
        out.append(f)
    return out


def apply_assessment(db: Session, patient_id: uuid.UUID, *, segment: str, score: int, level: str | None,
                     signals: list[str], predicted_lapse_days: int | None) -> None:
    db.execute(update(Patient).where(Patient.id == patient_id).values(
        segment=segment, risk_score=score, risk_level=level, signals=signals,
        predicted_lapse_days=predicted_lapse_days, scored_at=datetime.now(timezone.utc)))


def get_patient(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> Patient | None:
    p = db.get(Patient, patient_id)
    return p if p and p.tenant_id == tenant_id else None


def get_patients(db: Session, tenant_id: uuid.UUID, ids: list[uuid.UUID]) -> dict[uuid.UUID, Patient]:
    if not ids:
        return {}
    rows = db.scalars(select(Patient).where(Patient.tenant_id == tenant_id, Patient.id.in_(ids)))
    return {p.id: p for p in rows}


def count_opted_in_sms(db: Session, tenant_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(Patient).where(
        Patient.tenant_id == tenant_id, Patient.sms_opt_in.is_(True))) or 0


def find_patient_by_phone(db: Session, tenant_id: uuid.UUID, phone: str) -> Patient | None:
    return db.scalar(select(Patient).where(Patient.tenant_id == tenant_id, Patient.phone == phone).limit(1))


def find_patient_by_email(db: Session, tenant_id: uuid.UUID, email: str) -> Patient | None:
    return db.scalar(select(Patient).where(Patient.tenant_id == tenant_id, func.lower(Patient.email) == email.lower()).limit(1))


def list_segment(db: Session, tenant_id: uuid.UUID, segment: str, *, level: str | None = None,
                 min_days: int | None = None, max_days: int | None = None, now: datetime | None = None,
                 limit: int = 200) -> list[Patient]:
    now = now or datetime.now(timezone.utc)
    stmt = select(Patient).where(Patient.tenant_id == tenant_id, Patient.segment == segment, Patient.anonymised_at.is_(None))
    if level:
        stmt = stmt.where(Patient.risk_level == level)
    if min_days is not None:
        stmt = stmt.where(Patient.last_visit_at <= now - timedelta(days=min_days))
    if max_days is not None:
        stmt = stmt.where(Patient.last_visit_at > now - timedelta(days=max_days))
    order = Patient.risk_score.desc() if segment == "at_risk" else Patient.ltv.desc()
    return list(db.scalars(stmt.order_by(order).limit(limit)))


@dataclass
class VisitPrices:
    """Prices of completed visits, for the Dormant estimate. A one-off procedure never counts as a typical visit."""
    per_patient: dict[uuid.UUID, Decimal]  # median price of the patient's repeatable visits
    one_off: set[uuid.UUID]  # patients with a one-off procedure on file
    clinic: Decimal | None  # median price of the clinic's repeatable visits


def visit_prices(db: Session, tenant_id: uuid.UUID, segment: str, one_off_words: tuple[str, ...]) -> VisitPrices:
    """Median repeatable-visit prices for the patients in a segment, and for the whole clinic. A visit is one-off
    when its service name or category contains one of `one_off_words` (case ignored)."""
    pats = [f"%{w.lower()}%" for w in one_off_words]
    one_off = ("(lower(a.service_name) LIKE ANY(CAST(:pats AS text[])) "
               "OR lower(COALESCE(a.service_category, '')) LIKE ANY(CAST(:pats AS text[])))")
    priced = "a.tenant_id = :t AND a.status = 'closed' AND a.price > 0"
    params = {"t": tenant_id, "pats": pats, "seg": segment}
    rows = db.execute(sql_text(f"""
        SELECT a.patient_id,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY a.price) FILTER (WHERE NOT {one_off}),
               bool_or({one_off})
        FROM retention.appointments a JOIN retention.patients p ON p.id = a.patient_id
        WHERE {priced} AND p.segment = :seg AND p.anonymised_at IS NULL
        GROUP BY a.patient_id"""), params).all()
    clinic = db.scalar(sql_text(f"""SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY a.price)
                               FROM retention.appointments a WHERE {priced} AND NOT {one_off}"""), params)
    return VisitPrices(
        per_patient={r[0]: Decimal(str(r[1])) for r in rows if r[1] is not None},
        one_off={r[0] for r in rows if r[2]},
        clinic=Decimal(str(clinic)) if clinic is not None else None)


def query_segment(db: Session, tenant_id: uuid.UUID, segment: str, *, search: str | None = None,
                  ids: list[uuid.UUID] | None = None, offset: int = 0, limit: int | None = None) -> tuple[list[Patient], int]:
    """Everyone in a segment (no 200 cap), highest spend first, with an optional name or email search and paging.
    Returns the page and the total that match."""
    stmt = select(Patient).where(Patient.tenant_id == tenant_id, Patient.segment == segment, Patient.anonymised_at.is_(None))
    if ids is not None:
        stmt = stmt.where(Patient.id.in_(ids))
    if search and search.strip():
        like = "%" + search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        full = func.concat(Patient.first_name, " ", Patient.last_name)
        stmt = stmt.where(or_(full.ilike(like), Patient.email.ilike(like), Patient.phone.ilike(like)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    stmt = stmt.order_by(Patient.ltv.desc(), Patient.last_name, Patient.first_name, Patient.id).offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(db.scalars(stmt)), total


def segment_counts(db: Session, tenant_id: uuid.UUID) -> dict:
    rows = db.execute(select(Patient.segment, Patient.risk_level, func.count(), func.coalesce(func.sum(Patient.ltv), 0))
                      .where(Patient.tenant_id == tenant_id, Patient.anonymised_at.is_(None))
                      .group_by(Patient.segment, Patient.risk_level)).all()
    total = sum(r[2] for r in rows)
    out = {"total": total, "critical": 0, "high": 0, "watch": 0, "dormant": 0, "dormant_ltv": Decimal(0)}
    for seg, level, n, ltv in rows:
        if seg == "at_risk" and level in out:
            out[level] += n
        if seg == "dormant":
            out["dormant"] += n
            out["dormant_ltv"] += ltv
    return out


def save_snapshot(db: Session, tenant_id: uuid.UUID, now: datetime | None = None) -> None:
    from app.modules.patients.models import RiskSnapshot

    now = now or datetime.now(timezone.utc)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    c = segment_counts(db, tenant_id)
    snap = db.scalar(select(RiskSnapshot).where(RiskSnapshot.tenant_id == tenant_id, RiskSnapshot.day == day))
    if snap is None:
        snap = RiskSnapshot(tenant_id=tenant_id, day=day)
        db.add(snap)
    snap.critical, snap.high, snap.watch, snap.dormant = c["critical"], c["high"], c["watch"], c["dormant"]


def snapshot_before(db: Session, tenant_id: uuid.UUID, days: int = 7, now: datetime | None = None) -> dict | None:
    from app.modules.patients.models import RiskSnapshot

    now = now or datetime.now(timezone.utc)
    s = db.scalar(select(RiskSnapshot).where(RiskSnapshot.tenant_id == tenant_id,
                                             RiskSnapshot.day <= now - timedelta(days=days))
                  .order_by(RiskSnapshot.day.desc()).limit(1))
    return None if s is None else {"critical": s.critical, "high": s.high, "watch": s.watch, "dormant": s.dormant}


def find_patient_by_external(db: Session, tenant_id: uuid.UUID, source: str, external_id: str) -> Patient | None:
    return db.scalar(select(Patient).where(
        Patient.tenant_id == tenant_id, Patient.source == source, Patient.external_id == external_id))


def mark_email_opted_out(db: Session, patient_id: uuid.UUID, source: str = "link") -> None:
    if p := db.get(Patient, patient_id):
        consent.opt_out(db, p.tenant_id, "email", p.email, source, p)


def mark_email_opted_in(db: Session, patient_id: uuid.UUID, source: str = "link") -> None:
    """The patient chose to get email again (not a sync or an import)."""
    if p := db.get(Patient, patient_id):
        consent.opt_in(db, p, "email", source)


# ---------- for choosing a message ----------

@dataclass
class VisitFacts:
    """What one patient's visits say, for choosing a message or counting a group. No name, no contact detail."""

    services: list[tuple[str, str | None, str | None]]  # (service, category, practitioner), newest first
    last_visit_at: datetime | None
    visit_count: int
    provider: str | None
    spent: Decimal
    gender: str | None
    missed_last: bool = False  # the last appointment was a no-show
    starts: list[datetime] = field(default_factory=list)


RECENT_VISITS = 20


def visit_facts(db: Session, tenant_id: uuid.UUID, now: datetime, patient_id: uuid.UUID | None = None) -> dict[uuid.UUID, VisitFacts]:
    """One patient, or every patient of the clinic who has visited before `now`."""
    who = [Patient.tenant_id == tenant_id, Patient.id == patient_id if patient_id else Patient.last_visit_at < now]
    out = {p.id: VisitFacts([], p.last_visit_at, p.visit_count, p.primary_provider, p.ltv or Decimal(0), p.gender)
           for p in db.scalars(select(Patient).where(*who))}
    if not out:
        return out
    seen: set[uuid.UUID] = set()
    for pid, service, category, provider, start, status in db.execute(
            select(Appointment.patient_id, Appointment.service_name, Appointment.service_category, Appointment.provider_name,
                   Appointment.start_at, Appointment.status)
            .join(Patient, Patient.id == Appointment.patient_id)
            .where(*who, Appointment.status.in_(("closed", "no_show")), Appointment.start_at <= now)
            .order_by(Appointment.start_at.desc(), Appointment.external_id)):
        v = out[pid]
        if pid not in seen:
            seen.add(pid)
            v.missed_last = status == "no_show"
        if status == "closed" and len(v.services) < RECENT_VISITS:
            v.services.append((service, category, provider))
            v.starts.append(start)
    return out


def services_sold(db: Session, tenant_id: uuid.UUID) -> list[tuple[str, str | None]]:
    """(service, category) as this clinic writes them, most visits first, then the rest of its price list."""
    visits = db.execute(select(Appointment.service_name, Appointment.service_category)
                        .where(Appointment.tenant_id == tenant_id, Appointment.status == "closed", Appointment.service_name != "")
                        .group_by(Appointment.service_name, Appointment.service_category)
                        .order_by(func.count().desc(), Appointment.service_name)).all()
    catalog = db.execute(select(CatalogService.name, CatalogService.category)
                         .where(CatalogService.tenant_id == tenant_id, CatalogService.active.is_(True), CatalogService.name != "")
                         .order_by(CatalogService.name)).all()
    return [tuple(r) for r in (*visits, *catalog)]


def practitioners(db: Session, tenant_id: uuid.UUID) -> list[str]:
    """Who did the visits, as written in the clinic's records, most visits first."""
    return list(db.scalars(select(Appointment.provider_name)
                           .where(Appointment.tenant_id == tenant_id, Appointment.status == "closed", Appointment.provider_name.is_not(None),
                                  Appointment.provider_name != "")
                           .group_by(Appointment.provider_name).order_by(func.count().desc(), Appointment.provider_name)))


def genders_known(db: Session, tenant_id: uuid.UUID) -> bool:
    return db.scalar(select(Patient.id).where(Patient.tenant_id == tenant_id, Patient.gender.is_not(None)).limit(1)) is not None


# ---------- anonymising ----------

def wipe_identity(db: Session, p: Patient, by: str) -> None:
    """Remove who this is from the patient row and block every contact. Figures (visits, spend, dates) stay."""
    p.first_name, p.last_name, p.email, p.phone, p.gender = "", "", None, None, None
    p.external_id = f"erased:{p.id}"
    p.sms_opt_in = p.email_opt_in = p.whatsapp_opt_in = False
    p.source_updated_at, p.signals, p.risk_score, p.risk_level, p.predicted_lapse_days = None, [], 0, None, None
    p.anonymised_at = datetime.now(timezone.utc)
    suppress(db, p, "erasure", by)


# ---------- do not contact ----------

SUPPRESSION_REASONS = ("clinic_flag", "erasure")


def _suppressed_now(now: datetime | None = None):
    now = now or datetime.now(timezone.utc)
    return (Suppression.lifted_at.is_(None), or_(Suppression.until.is_(None), Suppression.until > now))


def suppression(db: Session, patient_id: uuid.UUID, now: datetime | None = None) -> str | None:
    """Why this patient may not be contacted ("erasure" wins over "clinic_flag"), or None."""
    reasons = set(db.scalars(select(Suppression.reason).where(Suppression.patient_id == patient_id, *_suppressed_now(now))))
    return next((r for r in ("erasure", "clinic_flag") if r in reasons), None)


def suppressed_patients(db: Session, tenant_id: uuid.UUID, now: datetime | None = None) -> set[uuid.UUID]:
    return set(db.scalars(select(Suppression.patient_id).where(Suppression.tenant_id == tenant_id, *_suppressed_now(now))))


def suppress(db: Session, patient: Patient, reason: str, by: str, until: datetime | None = None) -> Suppression:
    if reason not in SUPPRESSION_REASONS:
        raise ValueError("Unknown reason")
    row = Suppression(tenant_id=patient.tenant_id, patient_id=patient.id, reason=reason, until=until, created_by=by)
    db.add(row)
    db.flush()
    return row


def lift_suppression(db: Session, patient: Patient) -> int:
    """Take the clinic's own flag off. A mark for erasure stays: only the erasure itself ends it."""
    now = datetime.now(timezone.utc)
    rows = db.scalars(select(Suppression).where(Suppression.patient_id == patient.id, Suppression.reason == "clinic_flag",
                                                Suppression.lifted_at.is_(None))).all()
    for r in rows:
        r.lifted_at = now
    db.flush()
    return len(rows)
