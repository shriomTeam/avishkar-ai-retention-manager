"""Patient messages from a pool of approved templates. Nothing in this file talks to the AI about a patient.

Sending side: find the patient's segment, walk down the ladder to the first level with a usable template, pick one, fill
its slots here, and put the finished text on the card for staff to review.
Pool side: drafts (from the AI, from Avishkar or the starters) are checked, reviewed by Avishkar, then used or retired.
"""

import hashlib
import logging
import re
import uuid
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.events import emit
from app.core.message_rules import has_unfilled_slot, medicine_named
from app.modules import actions, ai_agent, brand, patients
from app.modules.templates import checks, segments
from app.modules.templates.local_text import local_draft
from app.modules.templates.models import MessageTemplate, TemplateJob
from app.modules.templates.starters import STARTERS
from app.modules.tenancy import Tenant, get_tenant, list_tenants, tenant_lang, tenant_setting

log = logging.getLogger(__name__)

# What each card is for. A kind that is not here never gets a text or an email, only a call script.
PURPOSES = {
    "outreach": "reactivation", "reactivation": "reactivation", "recall": "reminder", "package_expiry": "package",
    "review_request": "review", "nurture_thanks": "thanks", "nurture_reminder": "reminder", "nurture_followup": "followup",
}
CHANNELS = ("sms", "email")
NO_REPEAT_DAYS = 548  # 18 months
# A treatment cycle repeats every few weeks, so its messages may come back. The least recently used one goes first.
REPEATABLE = ("thanks", "reminder", "followup")
NO_TEMPLATE = "no_template"


class TemplateError(Exception):
    """A rule was broken. The API shows the text as a 409."""


# ---------------------------------------------------------------------------
# One patient
# ---------------------------------------------------------------------------

def _treatment(db: Session, action, patient) -> tuple[str | None, str | None]:
    """(treatment code, injector) the message is about: the nurture step's own treatment, else the most recent visit
    whose treatment may be used for outreach."""
    meta = action.meta or {}
    if meta.get("service"):
        return segments.treatment_code(meta["service"], meta.get("treatment")), patient.primary_provider
    for service, category, provider in patients.recent_services(db, patient.id):
        code = segments.treatment_code(service, category)
        if code and segments.TREATMENTS[code].outreach:
            return code, provider or patient.primary_provider
    return None, patient.primary_provider


def slot_values(tenant: Tenant, patient, treatment: str | None, injector: str | None, now: datetime) -> dict[str, str | None]:
    lang = tenant_lang(tenant)
    days = (now - patient.last_visit_at).days if patient.last_visit_at else None
    return {
        "first_name": (patient.first_name or "").strip() or None, "clinic_name": tenant.name.strip() or None,
        "injector_name": (injector or "").strip() or None, "treatment_name": segments.treatment_name(treatment, lang),
        "time_since_visit": segments.time_since(days, lang),
        "booking_link": tenant_setting(tenant, "booking_url") or None,
        "review_link": tenant_setting(tenant, "review_url") or None,
    }


def fill(text: str, values: dict[str, str | None]) -> str:
    """Put the values in, in one pass: a value that itself looks like a slot is left as plain text."""
    return re.sub(r"\{([a-z_]+)\}", lambda m: values.get(m.group(1)) or m.group(0), text)


def _finish(tpl: MessageTemplate, values: dict, voice: "brand.BrandVoice", clinic: str) -> dict:
    """The finished text for one patient, with the clinic's own greeting and email sign-off."""
    body = tpl.body
    opening = "Bonjour {first_name}," if tpl.language == "fr" else "Hi {first_name},"
    if body.startswith(opening):
        body = f"{brand.greeting_word(voice, tpl.language)} {{first_name}}," + body[len(opening):]
    out = {"body": fill(body, values), "template_id": str(tpl.id), "level": tpl.level}
    if tpl.channel == "email":
        out["subject"] = " ".join(fill(tpl.subject or "", values).split())[:200]
        out["body"] += f"\n\n{brand.sign_off_line(voice, clinic, tpl.language)}"
    return out


@dataclass
class _Context:
    tenant: Tenant
    patient: object
    purpose: str
    ladder: list[tuple[int, str]]
    values: dict[str, str | None]
    recent: dict[uuid.UUID, datetime]  # template family -> last sent to this patient


def _sent_families(db: Session, patient_id: uuid.UUID, now: datetime) -> dict[uuid.UUID, datetime]:
    when = func.coalesce(actions.Action.sent_at, actions.Action.approved_at)
    rows = db.execute(select(MessageTemplate.family_id, func.max(when))
                      .join(actions.Action, actions.Action.template_id == MessageTemplate.id)
                      .where(actions.Action.patient_id == patient_id, actions.Action.status.in_(("approved", "sent", "done")),
                             when >= now - timedelta(days=NO_REPEAT_DAYS))
                      .group_by(MessageTemplate.family_id))
    return {family: at for family, at in rows}


def _purpose(action, tenant: Tenant, now: datetime) -> str | None:
    """What the message is for. A reminder says the visit is coming up, so a client who is already due gets the
    follow-up wording. That happens on the first run after an import, or when a card waits for days."""
    purpose, due_on = PURPOSES.get(action.kind), (action.meta or {}).get("due_on")
    if purpose == "reminder" and due_on:
        today = now.astimezone(ZoneInfo(tenant.timezone or "UTC")).date()
        if date.fromisoformat(due_on) <= today:
            return "followup"
    return purpose


def _context(db: Session, action, tenant: Tenant, patient, now: datetime) -> _Context | None:
    purpose = _purpose(action, tenant, now)
    if purpose is None:
        return None
    treatment, injector = _treatment(db, action, patient)
    t = segments.traits(treatment, patient.last_visit_at, patient.visit_count, bool(injector), now)
    return _Context(tenant, patient, purpose, segments.ladder(t), slot_values(tenant, patient, treatment, injector, now),
                    _sent_families(db, patient.id, now))


def select_template(db: Session, c: _Context, channel: str, exclude: Collection[uuid.UUID] = ()) -> MessageTemplate | None:
    """The first ladder level with a usable template, then one of its versions. Patients are split evenly: the version
    this clinic used least goes next, and a fixed mix of patient and template breaks a tie."""
    pool = list(db.scalars(select(MessageTemplate).where(
        MessageTemplate.status == "approved", MessageTemplate.purpose == c.purpose, MessageTemplate.channel == channel,
        MessageTemplate.language == tenant_lang(c.tenant),
        or_(MessageTemplate.tenant_id.is_(None), MessageTemplate.tenant_id == c.tenant.id),
        MessageTemplate.segment_key.in_([k for _, k in c.ladder]))))
    pool = [t for t in pool if t.id not in exclude and all(c.values.get(s) for s in t.required_slots)
            and (c.purpose in REPEATABLE or t.family_id not in c.recent)]
    if not pool:
        return None
    used = dict(db.execute(select(actions.Action.template_id, func.count()).where(
        actions.Action.tenant_id == c.tenant.id, actions.Action.template_id.in_([t.id for t in pool]))
        .group_by(actions.Action.template_id)).all())
    never = datetime.min.replace(tzinfo=timezone.utc)
    for level, key in c.ladder:
        here = [t for t in pool if (t.level, t.segment_key) == (level, key)]
        if here:
            return min(here, key=lambda t: (c.recent.get(t.family_id, never), used.get(t.id, 0),
                                            hashlib.sha256(f"{c.patient.id}{t.id}".encode()).hexdigest()))
    return None


def _write(db: Session, action, exclude: Collection[uuid.UUID] = (), now: datetime | None = None,
           keep: dict | None = None) -> str:
    """Fill the card: a text and an email from the pool, and a call script. "ok", or "no_template". `keep`: messages
    already on the card that stay as they are."""
    now = now or datetime.now(timezone.utc)
    tenant = get_tenant(db, action.tenant_id)
    patient = patients.get_patient(db, action.tenant_id, action.patient_id)
    voice = brand.get_voice(db, tenant.id)
    c = _context(db, action, tenant, patient, now)
    drafts: dict = dict(keep or {})
    for ch in CHANNELS if c else ():
        if ch in drafts:
            continue
        tpl = select_template(db, c, ch, exclude) or (select_template(db, c, ch) if exclude else None)
        if tpl:
            drafts[ch] = _finish(tpl, c.values, voice, tenant.name)
    call = local_draft({
        "clinic_name": tenant.name, "booking_url": tenant_setting(tenant, "booking_url") or None,
        "review_url": tenant_setting(tenant, "review_url") or None, "patient_first_name": patient.first_name,
        "kind": action.kind, "main_treatment": patient.main_treatment, "context": action.context,
        "language": tenant_lang(tenant), "nurture": action.meta or None}, voice)
    script = call.call_script
    if action.channel == "call" and (action.meta or {}).get("instructions"):  # the clinic's own note for the front desk
        script += f"\n\n{action.meta['instructions']}"
    drafts["call"] = {"summary": " ".join(call.call_summary.split())[:400], "script": script[:2000]}

    channel = action.channel
    if channel in CHANNELS and channel not in drafts:  # no template for this one: the other message, if allowed
        ok = {o["key"] for o in actions.channel_options(patient) if o["available"]}
        channel = next((ch for ch in CHANNELS if ch in drafts and ch in ok), channel)
    main = drafts["call"] if channel not in CHANNELS else drafts.get(channel) or {}
    actions.apply_draft(db, action, action_text=call.action_text[:120], body=main.get("body") or main.get("summary"),
                        subject=main.get("subject"), call_script=main.get("script"), sentiment=None, channel=channel,
                        model=actions.TEMPLATE_POOL, fallback=False, drafts=drafts)
    missing = channel in CHANNELS and channel not in drafts
    action.block_reason = NO_TEMPLATE if missing else None
    if missing:
        log.info("no template for action %s (%s, %s)", action.id, action.kind, channel)
    return NO_TEMPLATE if missing else "ok"


def write_action(db: Session, action_id: uuid.UUID, now: datetime | None = None) -> str:
    """Prepare a new card. Safe to run twice."""
    action = actions.get_action(db, action_id)
    if action is None:
        raise LookupError("action not found")
    return _write(db, action, now=now) if action.status == "pending_ai" else "skipped"


def fill_missing(db: Session, action, now: datetime | None = None) -> None:
    """Look again for the messages a card misses. What it has already, and what staff typed, stays."""
    keep = {ch: action.drafts[ch] for ch in CHANNELS if ((action.drafts or {}).get(ch) or {}).get("template_id")}
    if len(keep) == len(CHANNELS) and (action.drafts or {}).get("call"):
        return
    typed = (action.channel, action.draft_subject, action.draft_body, action.template_id, action.template_level)
    _write(db, action, now=now, keep=keep)
    if action.edited:
        action.channel, action.draft_subject, action.draft_body, action.template_id, action.template_level = typed


def another_version(db: Session, action, now: datetime | None = None) -> str:
    """Staff asked for a different message. "ok", "no_other" (nothing else fits) or "no_template"."""
    current = {uuid.UUID(d["template_id"]) for d in (action.drafts or {}).values() if d.get("template_id")}
    before = action.template_id
    result = _write(db, action, exclude=current, now=now)
    action.edited = False
    return "no_other" if result == "ok" and before is not None and action.template_id == before else result


def send_problem(db: Session, action, clinic_name: str) -> str | None:
    """The last check of the text, right before it goes out. None when it may be sent. Campaigns, answers to a patient
    and texts typed by staff are not template messages and have their own checks."""
    if not actions.needs_template(action):
        return None
    if not action.edited:
        tpl = db.get(MessageTemplate, action.template_id) if action.template_id else None
        if tpl is None:
            return "no_approved_template"
        if tpl.status != "approved":
            return "template_retired"
    text = f"{action.draft_subject or ''}\n{action.draft_body or ''}"
    if has_unfilled_slot(text):
        return "empty_slot"
    if medicine_named(text, ignore=clinic_name):
        return "medicine_name"
    if action.channel == "sms" and len(action.draft_body or "") > actions.MESSAGE_LIMIT:
        return "too_long"
    return None


# ---------------------------------------------------------------------------
# Cards that have to be picked again
# ---------------------------------------------------------------------------

def _reopen(db: Session, rows) -> list[uuid.UUID]:
    ids = []
    for a in rows:
        a.status, a.block_reason = "pending_ai", None
        ids.append(a.id)
    db.flush()
    return ids


REOPEN_LIMIT = 500  # one approval may not queue more; the morning run picks up the rest


def reopen_waiting(db: Session, tenant_id: uuid.UUID | None = None, purpose: str | None = None,
                   language: str | None = None) -> list[uuid.UUID]:
    """Unedited cards without an approved template: nothing fitted then, or the AI wrote them before templates existed.
    Returns their ids; the caller commits and asks for the drafts again."""
    # A late reminder uses the follow-up wording (see _purpose), so a new follow-up template may fill those cards too.
    kinds = [k for k, p in PURPOSES.items() if purpose in (None, p) or (purpose == "followup" and p == "reminder")]
    q = select(actions.Action).where(
        actions.Action.status == "awaiting_approval", actions.Action.template_id.is_(None),
        actions.Action.edited.is_(False), actions.Action.channel.in_(CHANNELS),
        actions.Action.source.in_(actions.TEMPLATE_SOURCES), actions.Action.kind.in_(kinds))
    if language is not None:
        q = q.where(actions.Action.tenant_id.in_([t.id for t in list_tenants(db) if tenant_lang(t) == language]))
    if tenant_id is not None:
        q = q.where(actions.Action.tenant_id == tenant_id)
    return _reopen(db, db.scalars(q.order_by(actions.Action.priority.desc(), actions.Action.id).limit(REOPEN_LIMIT)
                                  .with_for_update(skip_locked=True)).all())


def _reopen_using(db: Session, template_id: uuid.UUID) -> list[uuid.UUID]:
    """Unsent, unedited cards that hold this template on any channel. An edited card keeps the text staff wrote."""
    ref = str(template_id)
    return _reopen(db, db.scalars(select(actions.Action).where(
        actions.Action.status == "awaiting_approval", actions.Action.edited.is_(False),
        or_(actions.Action.template_id == template_id, *(
            actions.Action.drafts[ch]["template_id"].astext == ref for ch in CHANNELS)))
        .with_for_update()).all())


# ---------------------------------------------------------------------------
# The pool (Avishkar only)
# ---------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_template(db: Session, template_id: uuid.UUID) -> MessageTemplate:
    t = db.scalar(select(MessageTemplate).where(MessageTemplate.id == template_id).with_for_update())
    if t is None:
        raise LookupError("template not found")
    return t


def _siblings(db: Session, purpose: str, channel: str, language: str, level: int, key: str) -> list[MessageTemplate]:
    """Live templates of the same segment."""
    return list(db.scalars(select(MessageTemplate).where(
        MessageTemplate.purpose == purpose, MessageTemplate.channel == channel, MessageTemplate.language == language,
        MessageTemplate.level == level, MessageTemplate.segment_key == key,
        MessageTemplate.status.in_(("in_review", "approved")))))


def _tags(channel: str, language: str, level: int, key: str) -> dict:
    f = segments.parse_key(level, key)
    return {"treatment": f.get("treatment") or f.get("category") or "any", "lapse_window": f.get("lapse_window") or "any",
            "visit_tier": f.get("visit_tier") or "any", "injector": "on_record" if f.get("injector_on_record") else "any",
            "language": language, "channel": channel}


def _add(db: Session, *, purpose: str, channel: str, language: str, level: int, key: str, subject: str | None, body: str,
         source: str, by: str, job_id: uuid.UUID | None = None) -> tuple[MessageTemplate | None, list[str]]:
    """Check one text and put it in review. Returns (template, []) or (None, why not)."""
    subject, body = (subject or "").strip() or None, (body or "").strip()
    live = _siblings(db, purpose, channel, language, level, key)
    why = checks.problems(subject=subject, body=body, channel=channel, language=language, others=[t.body for t in live])
    if why:
        return None, why
    taken = {t.variant for t in live}
    t = MessageTemplate(
        family_id=uuid.uuid4(), version=1, purpose=purpose, channel=channel, language=language, level=level, segment_key=key,
        variant=next((v for v in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if v not in taken), "Z"), subject=subject, body=body,
        required_slots=checks.slots_in(subject, body), tags=_tags(channel, language, level, key), source=source,
        created_by=by, job_id=job_id)
    db.add(t)
    db.flush()
    return t, []


def create(db: Session, *, purpose: str, channel: str, language: str, level: int, key: str, subject: str | None, body: str,
           by: str) -> MessageTemplate:
    _segment(level, key)
    t, why = _add(db, purpose=purpose, channel=channel, language=language, level=level, key=key, subject=subject, body=body,
                  source="avishkar", by=by)
    if t is None:
        raise TemplateError(". ".join(why))
    return t


def add_starters(db: Session, by: str) -> int:
    """Put the starter templates in review. Those already in the pool are left alone."""
    n = 0
    for s in STARTERS:
        if db.scalar(select(MessageTemplate.id).where(MessageTemplate.source == "starter", MessageTemplate.body == s["body"],
                                                      MessageTemplate.language == s["language"]).limit(1)):
            continue
        t, _ = _add(db, level=5, key=segments.UNIVERSAL, source="starter", by=by, **s)
        n += t is not None
    return n


def approve(db: Session, template_id: uuid.UUID, by: str) -> list[uuid.UUID]:
    """Avishkar signs off. An older approved version of the same template is retired. Returns cards to write again."""
    t = get_template(db, template_id)
    if t.status != "in_review":
        raise TemplateError(f"This template is {t.status.replace('_', ' ')}, not in review")
    why = checks.problems(subject=t.subject, body=t.body, channel=t.channel, language=t.language)
    if why:
        raise TemplateError(". ".join(why))
    t.status, t.reviewed_by, t.reviewed_at = "approved", by, _now()
    db.flush()
    again: list[uuid.UUID] = []
    for old in db.scalars(select(MessageTemplate).where(MessageTemplate.family_id == t.family_id, MessageTemplate.id != t.id,
                                                        MessageTemplate.status == "approved").with_for_update()).all():
        again += _retire(db, old)
    return again + reopen_waiting(db, purpose=t.purpose, language=t.language)


def reject(db: Session, template_id: uuid.UUID, reason: str, by: str) -> None:
    t = get_template(db, template_id)
    if t.status != "in_review":
        raise TemplateError(f"This template is {t.status.replace('_', ' ')}, not in review")
    if not reason.strip():
        raise TemplateError("Say why, so the next drafts can be better")
    t.status, t.reject_reason, t.reviewed_by, t.reviewed_at = "rejected", reason.strip()[:300], by, _now()


def edit(db: Session, template_id: uuid.UUID, *, subject: str | None, body: str, by: str) -> MessageTemplate:
    """New wording is a new version in review. An approved version stays in use until the new one is approved."""
    t = get_template(db, template_id)
    if t.status not in ("in_review", "approved"):
        raise TemplateError(f"This template is {t.status}")
    subject, body = (subject or "").strip() or None, (body or "").strip()
    if (subject, body) == (t.subject, t.body):
        raise TemplateError("The text is the same")
    others = [o.body for o in _siblings(db, t.purpose, t.channel, t.language, t.level, t.segment_key) if o.family_id != t.family_id]
    why = checks.problems(subject=subject, body=body, channel=t.channel, language=t.language, others=others)
    if why:
        raise TemplateError(". ".join(why))
    versions = list(db.scalars(select(MessageTemplate).where(MessageTemplate.family_id == t.family_id)))
    for old in versions:
        if old.status == "in_review":  # replaced before anyone approved it
            old.status, old.retired_at = "retired", _now()
    new = MessageTemplate(
        family_id=t.family_id, version=max(v.version for v in versions) + 1, tenant_id=t.tenant_id, purpose=t.purpose,
        channel=t.channel, language=t.language, level=t.level, segment_key=t.segment_key, variant=t.variant, subject=subject,
        body=body, required_slots=checks.slots_in(subject, body), tags=t.tags, source="avishkar", job_id=t.job_id, created_by=by)
    db.add(new)
    db.flush()
    return new


def _retire(db: Session, t: MessageTemplate) -> list[uuid.UUID]:
    t.status, t.retired_at = "retired", _now()
    db.flush()
    return _reopen_using(db, t.id)


def retire(db: Session, template_id: uuid.UUID) -> list[uuid.UUID]:
    """Never picked again, kept for the record. Returns the unsent cards that must get another message."""
    t = get_template(db, template_id)
    if t.status != "approved":
        raise TemplateError(f"This template is {t.status.replace('_', ' ')}, not approved")
    return _retire(db, t)


# ---------------------------------------------------------------------------
# New drafts from the AI: a category goes out, never a patient
# ---------------------------------------------------------------------------

WANTED = {1: 3, 2: 3, 3: 1, 4: 1, 5: 1}  # versions a segment should have: A/B/C at the specific levels, one elsewhere


def _segment(level: int, key: str) -> dict:
    try:
        return segments.parse_key(level, key)
    except ValueError as exc:
        raise TemplateError(str(exc)) from None


def build_spec(*, purpose: str, channel: str, language: str, level: int, key: str, count: int,
               booking_link: bool = False) -> "ai_agent.TemplateSpec":
    f = _segment(level, key)
    info = segments.TREATMENTS.get(f.get("treatment") or "")
    sensitive = info.sensitive if info else f.get("category") in ("injectables", "medical", "other", None)
    slots = ["first_name", "clinic_name"]
    if f.get("category") and not sensitive:
        slots.append("treatment_name")
    if f.get("injector_on_record"):
        slots.append("injector_name")
    if purpose == "reactivation" and f.get("lapse_window"):
        slots.append("time_since_visit")
    if purpose == "review":
        slots.append("review_link")
    elif booking_link:  # clinics without a booking link cannot use these templates
        slots.append("booking_link")
    return ai_agent.TemplateSpec(
        purpose=purpose, channel=channel, language=language, category=f.get("category"), sensitive=sensitive,
        treatment=None if sensitive else f.get("treatment"), lapse_window=f.get("lapse_window"), visit_tier=f.get("visit_tier"),
        injector_on_record=bool(f.get("injector_on_record")), slots=tuple(slots),
        max_characters=220 if channel == "sms" else 900, count=count)


def generate(db: Session, *, purpose: str, channel: str, language: str, level: int, key: str, by: str,
             booking_link: bool = False) -> TemplateJob:
    """Ask for the versions this segment still misses. Failed drafts are dropped with the reason; the rest wait for review."""
    live = _siblings(db, purpose, channel, language, level, key)
    count = WANTED.get(level, 1) - len(live)
    if count < 1:
        raise TemplateError("This segment already has enough templates, approved or in review")
    spec = build_spec(purpose=purpose, channel=channel, language=language, level=level, key=key, count=count,
                      booking_link=booking_link)
    if not ai_agent.ai_on(patient_data=False):
        raise TemplateError("The AI is off here. Write the template by hand instead")
    job = TemplateJob(level=level, segment_key=key, prompt=spec.model_dump(mode="json"), model=get_settings().gemini_model,
                      created_by=by, dropped=[])
    db.add(job)
    db.flush()
    try:
        drafts = ai_agent.draft_templates(spec)
    except Exception as exc:
        log.warning("template drafts failed: %s", type(exc).__name__)
        emit("ai_failed", severity="WARNING", ref=job.id, error=exc)
        job.status = "failed"
        return job
    dropped = []
    for d in drafts:
        subject = d.subject if channel == "email" else None
        t, why = _add(db, purpose=purpose, channel=channel, language=language, level=level, key=key, subject=subject,
                      body=d.body, source="ai", by=by, job_id=job.id)
        if t is not None and set(t.required_slots) - set(spec.slots):
            why = ["Uses a slot this segment cannot fill"]
            db.delete(t)
            db.flush()
        if why:
            dropped.append({"subject": subject, "body": d.body[:2000], "reasons": why})
        else:
            job.kept += 1
    job.dropped = dropped
    return job


# ---------------------------------------------------------------------------
# What the pool covers
# ---------------------------------------------------------------------------

OWN_TEMPLATES_FROM = 10  # a segment with fewer patients shares the level below it


def coverage(db: Session, purpose: str = "reactivation", now: datetime | None = None) -> list[dict]:
    """How many patients due for outreach fall in each segment, and how many templates it has. Counts only."""
    now = now or _now()
    counts: Counter = Counter()
    for tenant in list_tenants(db):
        lang, dormant = tenant_lang(tenant), int(tenant_setting(tenant, "dormant_days"))
        for v in patients.last_services(db, tenant.id, before=now - timedelta(days=dormant)):
            code = next((c for s, cat in v.services if (c := segments.treatment_code(s, cat)) and segments.TREATMENTS[c].outreach), None)
            for level, key in segments.ladder(segments.traits(code, v.last_visit_at, v.visit_count, v.injector, now)):
                counts[(lang, level, key)] += 1
    have = Counter()
    for lang, level, key, channel, status, n in db.execute(
            select(MessageTemplate.language, MessageTemplate.level, MessageTemplate.segment_key, MessageTemplate.channel,
                   MessageTemplate.status, func.count())
            .where(MessageTemplate.purpose == purpose, MessageTemplate.status.in_(("approved", "in_review")))
            .group_by(MessageTemplate.language, MessageTemplate.level, MessageTemplate.segment_key, MessageTemplate.channel,
                      MessageTemplate.status)):
        have[(lang, level, key, channel, status)] = n
    rows = []
    for (lang, level, key), n in counts.items():
        if level < 5 and n < OWN_TEMPLATES_FROM:
            continue
        rows.append({"language": lang, "level": level, "segment_key": key, "patients": n, "wanted": WANTED[level],
                     **{ch: {st: have[(lang, level, key, ch, st)] for st in ("approved", "in_review")} for ch in CHANNELS}})
    return sorted(rows, key=lambda r: (r["language"], r["level"], -r["patients"], r["segment_key"]))


def waiting_cards(db: Session) -> int:
    """Cards that found no template, in every clinic."""
    return db.scalar(select(func.count()).select_from(actions.Action).where(
        actions.Action.status == "awaiting_approval", actions.Action.block_reason == NO_TEMPLATE,
        actions.Action.edited.is_(False))) or 0


def list_templates(db: Session, status: str | None = None) -> list[MessageTemplate]:
    q = select(MessageTemplate)
    if status:
        q = q.where(MessageTemplate.status == status)
    return list(db.scalars(q.order_by(MessageTemplate.purpose, MessageTemplate.language, MessageTemplate.channel, MessageTemplate.level,
                                      MessageTemplate.segment_key, MessageTemplate.variant, MessageTemplate.version.desc()).limit(500)))


def status_counts(db: Session) -> dict[str, int]:
    rows = dict(db.execute(select(MessageTemplate.status, func.count()).group_by(MessageTemplate.status)).all())
    return {s: rows.get(s, 0) for s in ("in_review", "approved", "rejected", "retired")}


def used_counts(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """How many messages went out from each template."""
    if not ids:
        return {}
    return dict(db.execute(select(actions.Action.template_id, func.count()).where(
        actions.Action.template_id.in_(ids), actions.Action.status.in_(("sent", "done"))).group_by(actions.Action.template_id)).all())


def recent_jobs(db: Session, limit: int = 10) -> list[TemplateJob]:
    return list(db.scalars(select(TemplateJob).order_by(TemplateJob.created_at.desc()).limit(limit)))
