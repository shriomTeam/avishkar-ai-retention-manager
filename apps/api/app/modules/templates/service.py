"""Patient messages from a pool of approved templates. Nothing in this file talks to the AI about a patient.

Sending side: find the criteria the patient meets, take the most specific ones with a usable template, pick one, fill
its slots here, and put the finished text on the card for staff to review.
Pool side: every clinic has its own criteria and messages. Drafts (from the AI, written by hand or the starters) are checked,
approved by a platform admin, then used or retired. Every function here takes the clinic: nothing crosses between them.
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

from sqlalchemy import String, case, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.events import emit
from app.core.message_rules import OPT_OUT_LINES, has_unfilled_slot, medicine_named
from app.modules import actions, ai_agent, brand, clinic_services, patients, whatsapp_send
from app.modules.templates import checks, segments
from app.modules.templates.local_text import local_draft
from app.modules.templates.models import MessageTemplate, TemplateCriteria, TemplateJob
from app.modules.templates.starters import STARTERS
from app.modules.tenancy import Tenant, get_tenant, tenant_lang, tenant_setting

log = logging.getLogger(__name__)

# What each card is for. A kind that is not here never gets a text or an email, only a call script.
PURPOSES = {
    "outreach": "reactivation", "reactivation": "reactivation", "recall": "reminder", "package_expiry": "package",
    "review_request": "review", "nurture_thanks": "thanks", "nurture_reminder": "reminder", "nurture_followup": "followup",
}
# Call scripts come from the same pool. The nurture step "Call" is for a client who is due and has not booked.
CALL_PURPOSES = {**PURPOSES, "nurture_call": "followup"}
CHANNELS = ("sms", "email", "whatsapp")  # what is sent. A call script is read out by staff
# What we ask Meta to approve a WhatsApp message as. Utility is only for something about a visit the patient had, without an
# invitation to come back or to buy. Meta has the last word and can change it later; MessageTemplate.wa_category follows it.
# https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-categorization/
WA_CATEGORY = {"thanks": "utility"}
NO_REPEAT_DAYS = 548  # 18 months
# A treatment cycle repeats every few weeks, so its messages may come back. The least recently used one goes first.
REPEATABLE = ("thanks", "reminder", "followup")
NO_TEMPLATE = "no_template"


ADMIN = "platform admin "  # goes before the email in reviewed_by. Without it, someone at the clinic approved: owners did until templates moved to admin


def approved_by(t: MessageTemplate) -> str:
    return "avishkar" if (t.reviewed_by or "").startswith(ADMIN) else "clinic"


class TemplateError(Exception):
    """A rule was broken. The API shows the text as a 409."""


# ---------------------------------------------------------------------------
# One patient
# ---------------------------------------------------------------------------

@dataclass
class _Visit:
    """What the message is about: the patient's traits and the visit behind them."""

    traits: segments.Traits
    service: str | None = None  # as the clinic writes it
    group: str | None = None
    injector: str | None = None

    @property
    def names(self) -> dict[str, str]:
        return {segments.own_id(n): " ".join(n.split()) for n in (self.service, self.group, self.injector) if segments.own_id(n)}


def _visit(facts: "patients.VisitFacts", tenant: Tenant, now: datetime, meta: dict | None = None) -> _Visit:
    """The nurture step's own service, else the most recent visit whose treatment may be used for outreach."""
    code = service = group = None
    injector = facts.provider
    if (meta or {}).get("service"):
        service, code = meta["service"], segments.treatment_code(meta["service"], meta.get("treatment"))
        for name, category, provider in facts.services:
            if segments.own_id(name) == segments.own_id(service):
                group, injector = category, provider or injector
                break
    else:
        for name, category, provider in facts.services:
            found = segments.treatment_code(name, category)
            if found and segments.TREATMENTS[found].outreach:
                code, service, group, injector = found, name, category, provider or injector
                break
    t = segments.traits(
        code, facts.last_visit_at, facts.visit_count, bool((injector or "").strip()), now, service=segments.own_id(service),
        group=segments.own_id(group), staff=segments.own_id(injector), gender=facts.gender, spend=int(facts.spent),
        missed=facts.missed_last, when=segments.usual_time(facts.starts, ZoneInfo(tenant.timezone or "UTC")))
    return _Visit(t, service, group, injector)


def _channels(tenant: Tenant) -> tuple[str, ...]:
    """The kinds of message a card of this clinic gets. WhatsApp only once the clinic has a WhatsApp sender."""
    return CHANNELS if tenant.whatsapp_from_number else ("sms", "email")


def slot_values(tenant: Tenant, patient, visit: _Visit, now: datetime) -> dict[str, str | None]:
    lang, treatment = tenant_lang(tenant), visit.traits.treatment
    days = (now - patient.last_visit_at).days if patient.last_visit_at else None
    return {
        "first_name": (patient.first_name or "").strip() or None, "clinic_name": tenant.name.strip() or None,
        "injector_name": (visit.injector or "").strip() or None, "treatment_name": segments.treatment_name(treatment, lang),
        "service_name": segments.service_name(visit.service, treatment),
        "time_since_visit": segments.time_since(days, lang),
        "booking_link": tenant_setting(tenant, "booking_url") or None,
        "review_link": tenant_setting(tenant, "review_url") or None,
    }


def _opening(language: str) -> str:
    """How our messages start. The clinic's own greeting word takes its place on each card."""
    return "Bonjour {first_name}," if language == "fr" else "Hi {first_name},"


def fill(text: str, values: dict[str, str | None]) -> str:
    """Put the values in, in one pass: a value that itself looks like a slot is left as plain text."""
    return re.sub(r"\{([a-z_]+)\}", lambda m: values.get(m.group(1)) or m.group(0), text)


def _greet(body: str, language: str, voice: "brand.BrandVoice") -> str:
    """The clinic's own greeting word in the place of ours."""
    opening = _opening(language)
    return f"{brand.greeting_word(voice, language)} {{first_name}}," + body[len(opening):] if body.startswith(opening) else body


def _finish(tpl: MessageTemplate, c: "_Context", voice: "brand.BrandVoice") -> dict:
    """The finished text for one patient, with the clinic's own greeting and email sign-off."""
    values, clinic, body = c.values, c.tenant.name, tpl.body
    if tpl.channel == "whatsapp":  # word for word what Meta approved, its greeting included. A detail is always one line
        body, values = tpl.wa_body or tpl.body, {k: " ".join(v.split()) if v else v for k, v in values.items()}
    f = segments.parse_key(tpl.level, tpl.segment_key)
    if tpl.channel != "whatsapp":
        body = _greet(body, tpl.language, voice)
    slots = checks.slots_in(tpl.subject, tpl.body)
    out = {"body": fill(body, values), "template_id": str(tpl.id), "level": tpl.level,
           # For "How this message was made" on the card: the criteria that matched and what our code put in.
           "made": {"segment_key": tpl.segment_key, "source": tpl.source if tpl.source == "ai" or not tpl.job_id else "ai_changed", "approved_by": approved_by(tpl),
                    "names": {f[k]: c.visit.names.get(f[k], "") for k in ("service", "group", "staff") if k in f},
                    "details": {s: values.get(s) or "" for s in slots}}}
    if tpl.channel == "call":
        out["script"] = out.pop("body")
    if tpl.channel == "whatsapp":
        out["values"] = [values.get(s) or "" for s in whatsapp_send.slots_in_order(body)]  # what fills Meta's {{1}}, {{2}} ...
    if tpl.channel == "email":
        out["subject"] = " ".join(fill(tpl.subject or "", values).split())[:200]
        out["body"] += f"\n\n{brand.sign_off_line(voice, clinic, tpl.language)}"
    return out


@dataclass
class _Context:
    tenant: Tenant
    patient: object
    purpose: str
    visit: _Visit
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
    purpose, due_on = CALL_PURPOSES.get(action.kind), (action.meta or {}).get("due_on")
    if purpose == "reminder" and due_on:
        today = now.astimezone(ZoneInfo(tenant.timezone or "UTC")).date()
        if date.fromisoformat(due_on) <= today:
            return "followup"
    return purpose


def _context(db: Session, action, tenant: Tenant, patient, now: datetime) -> _Context | None:
    purpose = _purpose(action, tenant, now)
    if purpose is None:
        return None
    visit = _visit(patients.visit_facts(db, tenant.id, now, patient.id)[patient.id], tenant, now, action.meta)
    return _Context(tenant, patient, purpose, visit, slot_values(tenant, patient, visit, now), _sent_families(db, patient.id, now))


def select_template(db: Session, c: _Context, channel: str, exclude: Collection[uuid.UUID] = ()) -> MessageTemplate | None:
    """The most specific criteria with a usable template, then one of its versions. Patients are split evenly: the version
    this clinic used least goes next, and a fixed mix of patient and template breaks a tie."""
    pool = list(db.scalars(select(MessageTemplate).where(
        MessageTemplate.status == "approved", MessageTemplate.purpose == c.purpose, MessageTemplate.channel == channel,
        MessageTemplate.language == tenant_lang(c.tenant),
        MessageTemplate.tenant_id == c.tenant.id,
        or_(MessageTemplate.channel != "whatsapp", MessageTemplate.wa_status == "approved"))))
    if channel == "whatsapp" and pool:
        gw = whatsapp_send.gateway(db, c.tenant)
        pool = [t for t in pool if whatsapp_send.usable(gw, t.wa_account)]
        if pool and patients.whatsapp_offers_stopped(db, c.patient):  # only what is not marketing
            pool = [t for t in pool if t.wa_category == "utility"]
    pool = [t for t in pool if t.id not in exclude and segments.fits(c.visit.traits, t.level, t.segment_key) and all(c.values.get(s) for s in t.required_slots)
            and (c.purpose in REPEATABLE or channel == "call" or t.family_id not in c.recent)]
    if not pool:
        return None
    used = dict(db.execute(select(actions.Action.template_id, func.count()).where(
        actions.Action.tenant_id == c.tenant.id, actions.Action.template_id.in_([t.id for t in pool]))
        .group_by(actions.Action.template_id)).all())
    never = datetime.min.replace(tzinfo=timezone.utc)
    best = max(segments.rank(t.level, t.segment_key) for t in pool)
    return min((t for t in pool if segments.rank(t.level, t.segment_key) == best),
               key=lambda t: (c.recent.get(t.family_id, never), used.get(t.id, 0),
                              hashlib.sha256(f"{c.patient.id}{t.id}".encode()).hexdigest()))


def _call(db: Session, action, tenant: Tenant, patient, c: _Context | None, voice: "brand.BrandVoice",
          exclude: Collection[uuid.UUID] = ()) -> tuple[str, dict]:
    """(short line for staff, call draft). The script is an approved one from the pool. Without one it is the standard script
    of our own code, so staff can always call."""
    local = local_draft({
        "clinic_name": tenant.name, "booking_url": tenant_setting(tenant, "booking_url") or None,
        "review_url": tenant_setting(tenant, "review_url") or None, "patient_first_name": patient.first_name,
        "kind": action.kind, "main_treatment": patient.main_treatment, "context": action.context,
        "language": tenant_lang(tenant), "nurture": action.meta or None}, voice)
    tpl = (select_template(db, c, "call", exclude) or (select_template(db, c, "call") if exclude else None)) if c else None
    draft = _finish(tpl, c, voice) if tpl else {"script": local.call_script, "made": {"standard": True}}
    if action.channel == "call" and (action.meta or {}).get("instructions"):  # the clinic's own note for the front desk
        draft["script"] += f"\n\n{action.meta['instructions']}"
    return local.action_text[:120], {**draft, "summary": " ".join(local.call_summary.split())[:400], "script": draft["script"][:2000]}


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
    for ch in _channels(tenant) if c and action.kind in PURPOSES else ():
        if ch in drafts:
            continue
        tpl = select_template(db, c, ch, exclude) or (select_template(db, c, ch) if exclude else None)
        if tpl:
            drafts[ch] = _finish(tpl, c, voice)
    action_text, drafts["call"] = _call(db, action, tenant, patient, c, voice, exclude)

    channel = action.channel
    if channel in CHANNELS and channel not in drafts:  # no template for this one: the other message, if allowed
        ok = {o["key"] for o in actions.channel_options(patient, tenant) if o["available"]}
        channel = next((ch for ch in CHANNELS if ch in drafts and ch in ok), channel)
    main = drafts["call"] if channel not in CHANNELS else drafts.get(channel) or {}
    actions.apply_draft(db, action, action_text=action_text, body=main.get("body") or main.get("summary"),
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
    if len(keep) == len(_channels(get_tenant(db, action.tenant_id))) and (action.drafts or {}).get("call"):
        return
    typed = (action.channel, action.draft_subject, action.draft_body, action.template_id, action.template_level)
    _write(db, action, now=now, keep=keep)
    if action.edited:
        action.channel, action.draft_subject, action.draft_body, action.template_id, action.template_level = typed


def another_version(db: Session, action, now: datetime | None = None) -> str:
    """Staff asked for a different message. "ok", "no_other" (nothing else fits) or "no_template"."""
    current = {uuid.UUID(d["template_id"]) for d in (action.drafts or {}).values() if d.get("template_id")}
    before = action.template_id
    shown = {ch: action.drafts[ch]["template_id"] for ch in actions.selected_channels(action) if ((action.drafts or {}).get(ch) or {}).get("template_id")}
    result = _write(db, action, exclude=current, now=now)
    action.edited = False
    for ch, ref in shown.items():
        if ((action.drafts or {}).get(ch) or {}).get("template_id") != ref:
            actions.record_feedback(db, action, "swapped", uuid.UUID(ref))
    return "no_other" if result == "ok" and before is not None and action.template_id == before else result


# ---------------------------------------------------------------------------
# One WhatsApp message for a whole campaign
# ---------------------------------------------------------------------------

CAMPAIGN_PURPOSE = "reactivation"  # a campaign goes to dormant patients: nothing else fits them


def campaign_choices(db: Session, tenant: Tenant) -> list[MessageTemplate]:
    """The messages a WhatsApp campaign may use now: win-back messages in the clinic's language that the admin approved
    and that Meta approved for the account the clinic sends from."""
    m = MessageTemplate
    rows = db.scalars(select(m).where(
        m.tenant_id == tenant.id, m.channel == "whatsapp", m.purpose == CAMPAIGN_PURPOSE, m.status == "approved",
        m.language == tenant_lang(tenant), m.wa_status == "approved", m.wa_sid.is_not(None))
        .order_by(m.level.desc(), m.created_at, m.id)).all()
    if not rows:
        return []
    gw = whatsapp_send.gateway(db, tenant)
    return [t for t in rows if whatsapp_send.usable(gw, t.wa_account)]


def campaign_fit(db: Session, tenant: Tenant, tpl: MessageTemplate, people: list, now: datetime) -> dict[uuid.UUID, tuple[str | None, dict | None]]:
    """Per patient: (why this message cannot be theirs, None) or (None, the finished draft). The same rules as picking a
    message for a card: the group it is for, every detail it needs, and not one they already had."""
    a = actions.Action
    facts = patients.visit_facts(db, tenant.id, now)
    when = func.coalesce(a.sent_at, a.approved_at)
    had = set(db.scalars(select(a.patient_id).join(MessageTemplate, MessageTemplate.id == a.template_id).where(
        a.tenant_id == tenant.id, MessageTemplate.family_id == tpl.family_id, a.status.in_(("approved", "sent", "done")),
        when >= now - timedelta(days=NO_REPEAT_DAYS))))
    stopped = set() if tpl.wa_category == "utility" else patients.opted_out_among(db, tenant.id, patients.WA_OFFERS, [p.phone for p in people])
    voice = brand.get_voice(db, tenant.id)
    out: dict = {}
    for p in people:
        seen = facts.get(p.id) or patients.visit_facts(db, tenant.id, now, p.id).get(p.id)
        visit = _visit(seen, tenant, now) if seen else None
        values = slot_values(tenant, p, visit, now) if visit else {}
        if p.phone in stopped:
            out[p.id] = ("offers_stopped", None)
        elif visit is None or not segments.fits(visit.traits, tpl.level, tpl.segment_key):
            out[p.id] = ("other_group", None)
        elif not all(values.get(s) for s in tpl.required_slots):
            out[p.id] = ("missing_details", None)
        elif p.id in had:
            out[p.id] = ("already_received", None)
        else:
            out[p.id] = (None, _finish(tpl, _Context(tenant, p, CAMPAIGN_PURPOSE, visit, values, {}), voice))
    return out


def send_problem(db: Session, action, clinic_name: str) -> str | None:
    """The last check of the text, right before it goes out. None when it may be sent. Email and text campaigns, answers to
    a patient and texts typed by staff are not template messages and have their own checks."""
    if not actions.uses_template(action):
        return None
    if not action.edited:
        tpl = db.get(MessageTemplate, action.template_id) if action.template_id else None
        if tpl is None:
            return "no_approved_template"
        if tpl.status != "approved" or (action.channel == "whatsapp" and (tpl.wa_status != "approved" or not _ours(db, tpl))):
            return "template_retired"
    elif action.channel == "whatsapp":
        return "no_approved_template"  # Meta approved our wording, not a changed one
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


def reopen_waiting(db: Session, tenant_id: uuid.UUID, purpose: str | None = None) -> list[uuid.UUID]:
    """Unedited cards without an approved template: nothing fitted then, or the AI wrote them before templates existed.
    Returns their ids; the caller commits and asks for the drafts again."""
    # A late reminder uses the follow-up wording (see _purpose), so a new follow-up template may fill those cards too.
    kinds = [k for k, p in PURPOSES.items() if purpose in (None, p) or (purpose == "followup" and p == "reminder")]
    q = select(actions.Action).where(
        actions.Action.tenant_id == tenant_id, actions.Action.status == "awaiting_approval", actions.Action.template_id.is_(None),
        actions.Action.edited.is_(False), actions.Action.channel.in_(CHANNELS),
        actions.Action.source.in_(actions.TEMPLATE_SOURCES), actions.Action.kind.in_(kinds))
    return _reopen(db, db.scalars(q.order_by(actions.Action.priority.desc(), actions.Action.id).limit(REOPEN_LIMIT)
                                  .with_for_update(skip_locked=True)).all())


def _reopen_less_specific(db: Session, new: MessageTemplate) -> list[uuid.UUID]:
    """Unsent, unedited cards that hold a wider message than this new one, for patients who meet its criteria. Without
    this, a new message for facial patients would not show on the cards that wait today."""
    now, better, tenant = _now(), segments.rank(new.level, new.segment_key), get_tenant(db, new.tenant_id)
    current = actions.Action.drafts[new.channel]["template_id"].astext
    rows = db.execute(select(actions.Action, MessageTemplate.level, MessageTemplate.segment_key)
                      .join(MessageTemplate, cast(MessageTemplate.id, String) == current)
                      .where(actions.Action.tenant_id == new.tenant_id, actions.Action.status == "awaiting_approval",
                             actions.Action.edited.is_(False), MessageTemplate.purpose == new.purpose, MessageTemplate.language == new.language,
                             MessageTemplate.segment_key != new.segment_key)
                      .order_by(actions.Action.priority.desc(), actions.Action.id).limit(REOPEN_LIMIT)
                      .with_for_update(of=actions.Action, skip_locked=True)).all()
    hits = []
    for a, level, key in rows:
        if segments.rank(level, key) >= better:
            continue
        c = _context(db, a, tenant, patients.get_patient(db, a.tenant_id, a.patient_id), now)
        if c and segments.fits(c.visit.traits, new.level, new.segment_key):
            hits.append(a)
    return _reopen(db, hits)


def _renew_calls(db: Session, tenant_id: uuid.UUID, purpose: str) -> None:
    """A call script came into use or went out of use: choose again for the cards that wait. Only the script changes, so the
    message on the card, also one staff edited, stays as it is."""
    a, now, tenant, voice = actions.Action, _now(), get_tenant(db, tenant_id), brand.get_voice(db, tenant_id)
    kinds = [k for k, p in CALL_PURPOSES.items() if p == purpose or (purpose == "followup" and p == "reminder")]
    for card in db.scalars(select(a).where(
            a.tenant_id == tenant_id, a.status == "awaiting_approval", a.source.in_(actions.TEMPLATE_SOURCES), a.kind.in_(kinds),
            a.drafts["call"].is_not(None)).order_by(a.priority.desc(), a.id).limit(REOPEN_LIMIT).with_for_update(skip_locked=True)).all():
        patient = patients.get_patient(db, tenant_id, card.patient_id)
        _, draft = _call(db, card, tenant, patient, _context(db, card, tenant, patient, now), voice)
        card.drafts = {**card.drafts, "call": draft}
        if card.channel == "call":
            actions.use_draft(card, "call")
    db.flush()


def _reopen_using(db: Session, template_id: uuid.UUID) -> list[uuid.UUID]:
    """Unsent, unedited cards that hold this template on any channel. An edited card keeps the text staff wrote."""
    ref = str(template_id)
    return _reopen(db, db.scalars(select(actions.Action).where(
        actions.Action.status == "awaiting_approval", actions.Action.edited.is_(False),
        or_(actions.Action.template_id == template_id, *(
            actions.Action.drafts[ch]["template_id"].astext == ref for ch in CHANNELS)))
        .with_for_update()).all())


# ---------------------------------------------------------------------------
# A clinic's own pool
# ---------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_template(db: Session, tenant_id: uuid.UUID, template_id: uuid.UUID) -> MessageTemplate:
    t = db.scalar(select(MessageTemplate).where(MessageTemplate.id == template_id, MessageTemplate.tenant_id == tenant_id)
                  .with_for_update())
    if t is None:
        raise LookupError("template not found")
    return t


def _siblings(db: Session, tenant_id: uuid.UUID, purpose: str, channel: str, language: str, level: int, key: str) -> list[MessageTemplate]:
    """Live templates of the same segment."""
    return list(db.scalars(select(MessageTemplate).where(
        MessageTemplate.tenant_id == tenant_id, MessageTemplate.purpose == purpose, MessageTemplate.channel == channel, MessageTemplate.language == language,
        MessageTemplate.level == level, MessageTemplate.segment_key == key,
        MessageTemplate.status.in_(("in_review", "approved")))))


def _tags(channel: str, language: str, level: int, key: str) -> dict:
    f = segments.parse_key(level, key)
    return {"treatment": next((f[k] for k in ("service", "group", "treatment", "category") if k in f), "any"), "lapse_window": f.get("lapse_window") or "any",
            "visit_tier": f.get("visit_tier") or "any", "injector": "on_record" if f.get("injector_on_record") or f.get("staff") else "any",
            "language": language, "channel": channel}


def _add(db: Session, tenant_id: uuid.UUID, *, purpose: str, channel: str, language: str, level: int, key: str, subject: str | None, body: str,
         source: str, by: str, job_id: uuid.UUID | None = None) -> tuple[MessageTemplate | None, list[str]]:
    """Check one text and put it in review. Returns (template, []) or (None, why not)."""
    subject, body = (subject or "").strip() or None, (body or "").strip()
    live = _siblings(db, tenant_id, purpose, channel, language, level, key)
    why = checks.problems(subject=subject, body=body, channel=channel, language=language, others=[t.body for t in live])
    if why:
        return None, why
    _ensure_criteria(db, tenant_id, purpose, level, key, by)
    taken = {t.variant for t in live}
    t = MessageTemplate(
        family_id=uuid.uuid4(), version=1, tenant_id=tenant_id, purpose=purpose, channel=channel, language=language, level=level, segment_key=key,
        variant=next((v for v in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if v not in taken), "Z"), subject=subject, body=body,
        required_slots=checks.slots_in(subject, body), tags=_tags(channel, language, level, key), source=source,
        created_by=by, job_id=job_id)
    db.add(t)
    db.flush()
    return t, []


def create(db: Session, tenant_id: uuid.UUID, *, purpose: str, channel: str, language: str, level: int, key: str, subject: str | None, body: str,
           by: str) -> MessageTemplate:
    _segment(level, key)
    t, why = _add(db, tenant_id, purpose=purpose, channel=channel, language=language, level=level, key=key, subject=subject, body=body,
                  source="clinic", by=by)
    if t is None:
        raise TemplateError(". ".join(why))
    return t


def add_starters(db: Session, tenant_id: uuid.UUID, language: str, by: str) -> int:
    """Put the starter messages in the clinic's language in review. Those it has already are left alone."""
    n, have = 0, set(db.execute(select(MessageTemplate.channel, MessageTemplate.body).where(
        MessageTemplate.tenant_id == tenant_id, MessageTemplate.source == "starter")).tuples())
    texts = [{**s, "channel": "whatsapp"} for s in STARTERS if s["channel"] == "sms"] if get_tenant(db, tenant_id).whatsapp_from_number else []
    for s in STARTERS + texts:
        if s["language"] != language or (s["channel"], s["body"]) in have:
            continue
        t, _ = _add(db, tenant_id, level=5, key=segments.UNIVERSAL, source="starter", by=by, **s)
        n += t is not None
    return n


def approve(db: Session, tenant_id: uuid.UUID, template_id: uuid.UUID, by: str) -> list[uuid.UUID]:
    """Sign off: `by` is an admin (see ADMIN). An older approved version of the same template is retired. Returns cards to write again."""
    t = get_template(db, tenant_id, template_id)
    if t.status != "in_review":
        raise TemplateError("This message was approved, rejected or replaced already. Reload the page")
    why = checks.problems(subject=t.subject, body=t.body, channel=t.channel, language=t.language)
    if why:
        raise TemplateError(". ".join(why))
    t.status, t.reviewed_by, t.reviewed_at = "approved", by, _now()
    db.flush()
    if t.channel == "whatsapp":  # Meta decides next (see register_whatsapp). An older version stays in use until then
        return []
    return _put_in_use(db, t)


def _put_in_use(db: Session, t: MessageTemplate) -> list[uuid.UUID]:
    """The older versions of this message make way for it. Returns cards to write again."""
    again: list[uuid.UUID] = []
    if t.channel == "call":
        for old in db.scalars(select(MessageTemplate).where(MessageTemplate.family_id == t.family_id, MessageTemplate.id != t.id,
                                                            MessageTemplate.status == "approved").with_for_update()).all():
            old.status, old.retired_at = "retired", _now()
        db.flush()
        _renew_calls(db, t.tenant_id, t.purpose)
        return again
    for old in db.scalars(select(MessageTemplate).where(MessageTemplate.family_id == t.family_id, MessageTemplate.id != t.id,
                                                        MessageTemplate.status == "approved").with_for_update()).all():
        again += _retire(db, old)
    if t.language != tenant_lang(get_tenant(db, t.tenant_id)):
        return again  # written before the clinic changed its language: no card can use it now
    return again + reopen_waiting(db, t.tenant_id, purpose=t.purpose) + _reopen_less_specific(db, t)


# ---------------------------------------------------------------------------
# WhatsApp: the second approval, by Meta
# ---------------------------------------------------------------------------

def _ours(db: Session, t: MessageTemplate) -> bool:
    """Was this message approved for the WhatsApp account the clinic uses now? Not after a move to another provider or account."""
    return whatsapp_send.usable(whatsapp_send.gateway(db, get_tenant(db, t.tenant_id)), t.wa_account)


def register_whatsapp(db: Session, tenant_id: uuid.UUID, template_id: uuid.UUID) -> tuple[MessageTemplate, list[uuid.UUID]]:
    """Ask Meta about a message an admin approved, or read the answer when it was asked before. Safe to repeat.
    Returns the message and the cards to write again."""
    t = get_template(db, tenant_id, template_id)
    if t.channel != "whatsapp" or t.status != "approved":
        raise TemplateError("Only an approved WhatsApp message can be sent to Meta")
    tenant = get_tenant(db, tenant_id)
    gw, again = whatsapp_send.gateway(db, tenant), []
    if t.wa_sid is None and not tenant.whatsapp_from_number and not gw.live:
        return t, []  # nobody to ask yet: test mode must not count it as approved. refresh_whatsapp sends it once there is a number
    if t.wa_sid and not whatsapp_send.usable(gw, t.wa_account):  # the clinic moved: ask the new account, take it off the cards until then
        if t.wa_status == "approved":
            again = _reopen_using(db, t.id)
        t.wa_sid = t.wa_status = None
    if t.wa_sid is None or t.wa_status in (None, "error"):
        if t.wa_sid is None:
            t.wa_body = _greet(t.body, t.language, brand.get_voice(db, tenant_id))
        name, category = f"{t.purpose}_{t.language}_{t.id.hex}", WA_CATEGORY.get(t.purpose, "marketing")
        samples = {"first_name": "Marie", "clinic_name": tenant.name, "injector_name": "Dr Martin",
                   "treatment_name": "soin du visage" if t.language == "fr" else "facial",
                   "service_name": "Soin du visage" if t.language == "fr" else "Glow facial",
                   "time_since_visit": segments.time_since(214, t.language) or "",
                   "booking_link": tenant_setting(tenant, "booking_url") or "https://example.com/book",
                   "review_link": tenant_setting(tenant, "review_url") or "https://example.com/review"}
        try:
            if t.wa_sid is None:
                t.wa_account = gw.account
                # The opt-out line is part of the wording, so no message can go out without it.
                t.wa_sid = gw.create_wording(name=name, language=t.language, text=whatsapp_send.numbered(t.wa_body) + OPT_OUT_LINES[t.language],
                                             samples=[samples[s] for s in whatsapp_send.slots_in_order(t.wa_body)],
                                             category=category)
                t.wa_category = category
            answer = gw.ask(t.wa_sid, name, category)
        except whatsapp_send.ContentError as exc:
            log.warning("whatsapp template %s was not sent to Meta: %s", t.id, exc)
            emit("whatsapp_template_failed", severity="WARNING", tenant_id=tenant_id, ref=t.id, error=exc)
            answer = ("error", str(exc))
        return t, list(dict.fromkeys(again + _whatsapp_answer(db, t, *answer)))
    try:
        return t, _whatsapp_check(db, t, gw)
    except whatsapp_send.ContentError as exc:
        raise TemplateError(str(exc)) from None


def _whatsapp_check(db: Session, t: MessageTemplate, gw: whatsapp_send.Gateway) -> list[uuid.UUID]:
    try:
        answer = gw.check(t.wa_sid)
    except whatsapp_send.ContentGone as exc:
        t.wa_sid, answer = None, ("error", str(exc))  # an admin can send it again
    return _whatsapp_answer(db, t, *answer)


def whatsapp_event(db: Session, account: str, ref: str, status: str, reason: str | None) -> list[uuid.UUID]:
    """The provider tells us about a message by itself. Returns the cards to write again."""
    t = db.scalar(select(MessageTemplate).where(MessageTemplate.wa_sid == ref, MessageTemplate.wa_account == account,
                                                MessageTemplate.status == "approved").with_for_update())
    return _whatsapp_answer(db, t, status, reason) if t else []


def _whatsapp_answer(db: Session, t: MessageTemplate, status: str, reason: str | None = None, category: str | None = None) -> list[uuid.UUID]:
    t.wa_category = category or t.wa_category
    before, t.wa_status, t.wa_reason, t.wa_checked_at = t.wa_status, status, (reason or None) and reason[:300], _now()
    db.flush()
    if status == "approved" and before != "approved":
        ids = _put_in_use(db, t)
        add_whatsapp(db, get_tenant(db, t.tenant_id))
        return ids
    if before == "approved" and status != "approved":
        emit("whatsapp_template_stopped", severity="WARNING", tenant_id=t.tenant_id, ref=t.id)
        return _reopen_using(db, t.id)  # paused or switched off by Meta: the cards that hold it need another one
    return []


def refresh_whatsapp(db: Session, limit: int = 10) -> list[uuid.UUID]:
    """Read Meta's answers: every 10 minutes for messages that wait or are paused, once a day for those in use, because
    Meta can stop a message later. Messages approved before the clinic had a WhatsApp number are sent to Meta now.
    Returns the cards to write again."""
    m, now = MessageTemplate, _now()
    default, own = whatsapp_send.expected_accounts(db)  # a clinic that moved to another account: its messages are asked again
    account = case(own, value=m.tenant_id, else_=default) if own else literal(default)
    due = db.scalars(select(m).where(
        m.channel == "whatsapp", m.status == "approved",
        or_(m.wa_sid.is_(None) & m.wa_status.is_(None) & (m.reviewed_at < now - timedelta(minutes=2))
            & m.tenant_id.in_(select(Tenant.id).where(Tenant.whatsapp_from_number.is_not(None))),
            m.wa_sid.is_not(None) & or_(
                (account != "mock") & (account != func.coalesce(m.wa_account, "")),
                m.wa_status.in_(("pending", "paused")) & (m.wa_checked_at < now - timedelta(minutes=10)),
                (m.wa_status == "approved") & (m.wa_checked_at < now - timedelta(hours=6)))))
        .order_by(m.wa_checked_at).limit(limit).with_for_update(skip_locked=True)).all()
    ids: list[uuid.UUID] = []
    for t in due:
        try:
            gw = whatsapp_send.gateway(db, get_tenant(db, t.tenant_id))
            ids += _whatsapp_check(db, t, gw) if t.wa_sid and whatsapp_send.usable(gw, t.wa_account) else register_whatsapp(db, t.tenant_id, t.id)[1]
        except whatsapp_send.ContentError as exc:
            log.warning("could not check whatsapp template %s: %s", t.id, exc)
            t.wa_checked_at = now  # try again later, with the others first
    return list(dict.fromkeys(ids))


def add_whatsapp(db: Session, tenant: Tenant) -> int:
    """Put a WhatsApp message on the waiting cards that have none. What is on them already stays as it is."""
    if not tenant.whatsapp_from_number:
        return 0
    a, now, voice, n = actions.Action, _now(), brand.get_voice(db, tenant.id), 0
    for card in db.scalars(select(a).where(
            a.tenant_id == tenant.id, a.status == "awaiting_approval", a.source.in_(actions.TEMPLATE_SOURCES), a.kind.in_(PURPOSES),
            a.drafts["whatsapp"].is_(None)).order_by(a.priority.desc(), a.id).limit(REOPEN_LIMIT).with_for_update(skip_locked=True)).all():
        c = _context(db, card, tenant, patients.get_patient(db, tenant.id, card.patient_id), now)
        tpl = select_template(db, c, "whatsapp") if c else None
        if tpl:
            card.drafts = {**(card.drafts or {}), "whatsapp": _finish(tpl, c, voice)}
            n += 1
    db.flush()
    return n


def whatsapp_message(db: Session, action) -> tuple[tuple[str, dict[str, str]], str] | None:
    """The approved wording behind this card with the details for its places, and Meta's category for it (it decides the
    price). None when the card has no such wording."""
    draft = (action.drafts or {}).get("whatsapp") or {}
    tpl = db.get(MessageTemplate, action.template_id) if action.template_id else None
    if tpl is None or not tpl.wa_sid or not _ours(db, tpl) or draft.get("template_id") != str(tpl.id):
        return None
    return (tpl.wa_sid, whatsapp_send.variables(draft.get("values") or [])), tpl.wa_category or "marketing"


def whatsapp_counts(db: Session, tenant: Tenant) -> dict[str, int]:
    """For the setup pages: messages Meta approved, and those that wait for Meta. After a move to another account, all wait again."""
    m = MessageTemplate
    account = whatsapp_send.gateway(db, tenant).account
    status = m.wa_status if account == "mock" else case((func.coalesce(m.wa_account, "") == account, m.wa_status), else_="pending")
    n = dict(db.execute(select(status, func.count()).where(
        m.tenant_id == tenant.id, m.channel == "whatsapp", m.status == "approved", m.wa_sid.is_not(None), m.language == tenant_lang(tenant))
        .group_by(status)).all())
    return {"ready": n.get("approved", 0), "waiting": n.get("pending", 0)}


def reject(db: Session, tenant_id: uuid.UUID, template_id: uuid.UUID, reason: str, by: str) -> None:
    t = get_template(db, tenant_id, template_id)
    if t.status != "in_review":
        raise TemplateError("This message was approved, rejected or replaced already. Reload the page")
    if not reason.strip():
        raise TemplateError("Say why, so the next drafts can be better")
    t.status, t.reject_reason, t.reviewed_by, t.reviewed_at = "rejected", reason.strip()[:300], by, _now()


def edit(db: Session, tenant_id: uuid.UUID, template_id: uuid.UUID, *, subject: str | None, body: str, by: str) -> MessageTemplate:
    """New wording is a new version in review. An approved version stays in use until the new one is approved."""
    t = get_template(db, tenant_id, template_id)
    if t.status not in ("in_review", "approved"):
        raise TemplateError("This message was approved, rejected or replaced already. Reload the page")
    subject, body = (subject or "").strip() or None, (body or "").strip()
    # Wording taken over from a card starts with the clinic's greeting of today. Kept, it would not follow a later change.
    greeting = f"{brand.greeting_word(brand.get_voice(db, tenant_id), t.language)} {{first_name}},"
    if body.startswith(greeting):
        body = _opening(t.language) + body[len(greeting):]
    if (subject, body) == (t.subject, t.body):
        raise TemplateError("The text is the same")
    others = [o.body for o in _siblings(db, tenant_id, t.purpose, t.channel, t.language, t.level, t.segment_key) if o.family_id != t.family_id]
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
        body=body, required_slots=checks.slots_in(subject, body), tags=t.tags, source="clinic", job_id=t.job_id, created_by=by)
    db.add(new)
    db.flush()
    return new


def _retire(db: Session, t: MessageTemplate) -> list[uuid.UUID]:
    t.status, t.retired_at = "retired", _now()
    db.flush()
    if t.channel == "call":
        _renew_calls(db, t.tenant_id, t.purpose)
        return []
    return _reopen_using(db, t.id)


def retire(db: Session, tenant_id: uuid.UUID, template_id: uuid.UUID) -> list[uuid.UUID]:
    """Never picked again, kept for the record. Returns the unsent cards that must get another message."""
    t = get_template(db, tenant_id, template_id)
    if t.status != "approved":
        raise TemplateError("This message was approved, rejected or replaced already. Reload the page")
    return _retire(db, t)


# ---------------------------------------------------------------------------
# New drafts from the AI: a category goes out, never a patient
# ---------------------------------------------------------------------------

WANTED = {1: 3, 2: 3, 3: 1, 4: 1, 5: 1}  # versions a segment should have: A/B/C at the specific levels, one elsewhere
AI_REQUESTS_A_DAY = 50  # for one clinic
ASKED_TOO_OFTEN = "The AI was asked many times today. Try again tomorrow, or write the message yourself"
MAX_VERSIONS = 6  # live versions of one message. More than that and nobody can tell which one works


def _segment(level: int, key: str) -> dict:
    try:
        return segments.parse_key(level, key)
    except ValueError as exc:
        raise TemplateError(str(exc)) from None


def build_spec(*, purpose: str, channel: str, language: str, level: int, key: str, count: int,
               booking_link: bool = False, own: "OwnNames | None" = None) -> "ai_agent.TemplateSpec":
    """What the AI is told. A service of the clinic becomes our fixed treatment here. Names, gender, spending and visit times
    stay with us: they decide who gets the message, not how it is written."""
    f = _segment(level, key)
    if own and (f.get("service") or f.get("group")):
        f = {**f, **own.kind(f)}
    info = segments.TREATMENTS.get(f.get("treatment") or "")
    sensitive = info.sensitive if info else f.get("category") in ("injectables", "medical", "other", None)
    slots = ["first_name", "clinic_name"]
    if f.get("category") and not sensitive:
        slots.append("treatment_name")
    if f.get("injector_on_record") or f.get("staff"):
        slots.append("injector_name")
    if purpose == "reactivation" and f.get("lapse_window"):
        slots.append("time_since_visit")
    if channel == "call":
        pass  # nobody reads a link out on the phone
    elif purpose == "review":
        slots.append("review_link")
    elif booking_link:  # clinics without a booking link cannot use these templates
        slots.append("booking_link")
    return ai_agent.TemplateSpec(
        purpose=purpose, channel=channel, language=language, category=f.get("category"), sensitive=sensitive,
        treatment=None if sensitive else f.get("treatment"), lapse_window=f.get("lapse_window"), visit_tier=f.get("visit_tier"),
        injector_on_record=bool(f.get("injector_on_record") or f.get("staff")), missed_last_visit=bool(f.get("missed")), slots=tuple(slots),
        max_characters={"sms": 220, "whatsapp": 500, "call": 600}.get(channel, 900), count=count)


def _asked_today(db: Session, tenant_id: uuid.UUID) -> int:
    """AI calls in the last 24 hours."""
    return db.scalar(select(func.count(func.distinct(func.coalesce(TemplateJob.batch_id, TemplateJob.id)))).where(
        TemplateJob.tenant_id == tenant_id, TemplateJob.created_at >= _now() - timedelta(days=1)))


def prepare_job(db: Session, tenant_id: uuid.UUID, *, purpose: str, channel: str, language: str, level: int, key: str, by: str,
                booking_link: bool = False, count: int | None = None) -> TemplateJob:
    """Write down what the AI will be asked: `count` versions, or those this segment still misses. Nothing is sent yet,
    so the page can show the request first. `run_job` sends it."""
    live = _siblings(db, tenant_id, purpose, channel, language, level, key)
    count = WANTED.get(level, 1) - len(live) if count is None else min(count, MAX_VERSIONS - len(live))
    if count < 1:
        raise TemplateError("There are enough versions already, in use or waiting for approval")
    spec = build_spec(purpose=purpose, channel=channel, language=language, level=level, key=key, count=count,
                      booking_link=booking_link, own=own_names(db, tenant_id))
    if not ai_agent.ai_on(patient_data=False):
        raise TemplateError("The AI is off here. Write the message by hand instead")
    if _asked_today(db, tenant_id) >= AI_REQUESTS_A_DAY:
        raise TemplateError(ASKED_TOO_OFTEN)
    job = TemplateJob(tenant_id=tenant_id, level=level, segment_key=key, prompt=spec.model_dump(mode="json"), model=get_settings().gemini_model,
                      created_by=by, dropped=[], status="ready")
    db.add(job)
    db.flush()
    return job


def run_job(db: Session, tenant_id: uuid.UUID, job_id: uuid.UUID) -> TemplateJob:
    """Send a prepared request, once. Failed drafts are dropped with the reason; the rest wait for review."""
    job = db.scalar(select(TemplateJob).where(TemplateJob.id == job_id, TemplateJob.tenant_id == tenant_id).with_for_update())
    if job is None:
        raise LookupError("job not found")
    if job.status != "ready" or job.batch_id:
        raise TemplateError("This request was sent already")
    if not ai_agent.ai_on(patient_data=False):
        raise TemplateError("The AI is off here. Write the message by hand instead")
    spec = ai_agent.TemplateSpec(**job.prompt)  # what was shown is what is sent
    try:
        drafts = ai_agent.draft_templates(spec)
    except Exception as exc:
        log.warning("template drafts failed: %s", type(exc).__name__)
        emit("ai_failed", severity="WARNING", ref=job.id, error=exc)
        job.status = "failed"
        return job
    return _keep(db, job, spec, drafts)


def _keep(db: Session, job: TemplateJob, spec: ai_agent.TemplateSpec, drafts: list) -> TemplateJob:
    """Check the AI's drafts for one request: the ones that pass wait for review."""
    purpose, channel, language, tenant_id = spec.purpose, spec.channel, spec.language, job.tenant_id
    level, key, by = job.level, job.segment_key, job.created_by
    dropped = []
    for d in drafts:
        subject = d.subject if channel == "email" else None
        t, why = _add(db, tenant_id, purpose=purpose, channel=channel, language=language, level=level, key=key, subject=subject,
                      body=d.body, source="ai", by=by, job_id=job.id)
        if t is not None and set(t.required_slots) - set(spec.slots):
            why = ["Uses a detail these patients may not have"]
            db.delete(t)
            db.flush()
        if why:
            dropped.append({"subject": subject, "body": d.body[:2000], "reasons": why})
        else:
            job.kept += 1
    job.dropped, job.status = dropped, "done"
    return job


def kept_drafts(db: Session, job_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[MessageTemplate]]:
    """The drafts that passed our checks, as the AI wrote them, for each request."""
    out: dict[uuid.UUID, list[MessageTemplate]] = {}
    for t in db.scalars(select(MessageTemplate).where(MessageTemplate.job_id.in_(job_ids), MessageTemplate.source == "ai",
                                                      MessageTemplate.version == 1).order_by(MessageTemplate.variant)):
        out.setdefault(t.job_id, []).append(t)
    return out


# ---------------------------------------------------------------------------
# Criteria: which patients a group of messages is for
# ---------------------------------------------------------------------------

OWN_TEMPLATES_FROM = 10  # a group of patients is proposed as new criteria from this size


@dataclass
class OwnNames:
    """The services, service categories and practitioners in one clinic's own records, by id. For its own pages only."""

    services: dict[str, dict]  # id -> {"name", "group" (id or None), "code" (our fixed treatment)}
    groups: dict[str, str]
    staff: dict[str, str]

    @property
    def names(self) -> dict[str, str]:
        return {**self.groups, **self.staff, **{k: v["name"] for k, v in self.services.items()}}

    def kind(self, f: dict) -> dict:
        """Our own treatment and category behind a service, or behind a whole category when its services agree."""
        codes = {v["code"] for k, v in self.services.items() if k == f.get("service") or (f.get("group") and v["group"] == f["group"])}
        wide = {segments.TREATMENTS[c].category for c in codes}
        if len(wide) != 1 and (not codes or any(segments.TREATMENTS[c].sensitive for c in codes)):
            return {"treatment": None, "category": "other"}  # handled as a treatment that may not be named
        mixed = len(codes) > 1 and any(segments.TREATMENTS[c].sensitive for c in codes)
        sensitive = next((c for c in sorted(codes) if segments.TREATMENTS[c].sensitive), None)
        code = next(iter(codes)) if len(codes) == 1 else sensitive if mixed else None
        return {"treatment": code, "category": next(iter(wide)) if len(wide) == 1 else None}


def own_names(db: Session, tenant_id: uuid.UUID) -> OwnNames:
    """What this clinic sells and who works there: its visits, its price list and its Services page. Add-ons and
    treatments we do not write about are left out."""
    out = OwnNames({}, {}, {})
    off = clinic_services.switched_off(db, tenant_id)  # staff switched them off: never offered, even with past visits
    for name, category in (*patients.services_sold(db, tenant_id), *clinic_services.sold(db, tenant_id)):
        if clinic_services.key_for(name) in off:
            continue
        code, key, group = segments.treatment_code(name, category), segments.own_id(name), segments.own_id(category)
        if not key or code is None or not segments.TREATMENTS[code].outreach:
            continue
        if group:
            out.groups.setdefault(group, " ".join(category.split()))
        row = out.services.setdefault(key, {"name": " ".join(name.split()), "group": group, "code": code})
        row["group"] = row["group"] or group
    for name in patients.practitioners(db, tenant_id):
        if key := segments.own_id(name):
            out.staff.setdefault(key, " ".join(name.split()))
    return out


def readable(db: Session, tenant_id: uuid.UUID, key: str) -> str:
    """A segment key with the clinic's own names in the place of their ids, for its audit log."""
    if not re.search(r"(?:[sg]:|staff=)", key):
        return key
    names = own_names(db, tenant_id).names
    return re.sub(r"(?<=[sg]:)[0-9a-f]{10}|(?<=staff=)[0-9a-f]{10}", lambda m: names.get(m[0], m[0]), key)


def _ensure_criteria(db: Session, tenant_id: uuid.UUID, purpose: str, level: int, key: str, by: str) -> None:
    db.execute(insert(TemplateCriteria).values(id=uuid.uuid4(), tenant_id=tenant_id, purpose=purpose, level=level, segment_key=key, name="",
                                                        created_by=by)
               .on_conflict_do_update(index_elements=["tenant_id", "purpose", "segment_key"], set_={"archived_at": None}))


def check_criteria(*, purpose: str, treatment: str | None = None, category: str | None = None, lapse_window: str | None = None,
                   visit_tier: str | None = None, injector: bool = False, own: OwnNames | None = None, **more) -> tuple[int, str]:
    """The segment behind the choices made on the page. `more`: service, group, staff, gender, spend, missed, when."""
    if treatment and (treatment == "other" or not segments.TREATMENTS[treatment].outreach):
        raise TemplateError("We do not write to patients about this treatment")
    if lapse_window and purpose != "reactivation":
        raise TemplateError("Time since the last visit is only for win-back messages")
    if sum(bool(x) for x in (more.get("service"), more.get("group"), treatment or category)) > 1:
        raise TemplateError("Choose one service, one category or one kind of treatment")
    for name, known in (("service", own and own.services), ("group", own and own.groups), ("staff", own and own.staff)):
        if more.get(name) and more[name] not in (known or {}):
            raise TemplateError("This is not in the clinic's records any more. Reload the page")
    level, key = segments.segment(treatment, None if treatment else category, lapse_window, visit_tier, injector, **more)
    _segment(level, key)
    return level, key


def find_criteria(db: Session, tenant_id: uuid.UUID, purpose: str, key: str) -> TemplateCriteria | None:
    return db.scalar(select(TemplateCriteria).where(TemplateCriteria.tenant_id == tenant_id, TemplateCriteria.purpose == purpose,
                                                    TemplateCriteria.segment_key == key, TemplateCriteria.archived_at.is_(None)))


def create_criteria(db: Session, tenant_id: uuid.UUID, *, purpose: str, name: str, by: str, **choices) -> TemplateCriteria:
    level, key = check_criteria(purpose=purpose, own=own_names(db, tenant_id), **choices)
    if find_criteria(db, tenant_id, purpose, key):
        raise TemplateError("These criteria exist already")
    _ensure_criteria(db, tenant_id, purpose, level, key, by)
    c = find_criteria(db, tenant_id, purpose, key)
    db.refresh(c)  # archived earlier in this session: the row changed under it
    c.name = " ".join(name.split())[:80]
    db.flush()
    return c


TREATMENT_CHANNELS = ("sms", "email")  # what is drafted for each reason and group of treatments


def _treatment_group(code: str) -> tuple[int, str]:
    """The segment a kind of treatment is drafted for. Every injectable is sensitive, so the AI would get the same request
    for each kind: they share one set of messages."""
    category = segments.TREATMENTS[code].category
    return segments.segment(category=category) if category == "injectables" else segments.segment(code)


def treatment_plan(db: Session, tenant_id: uuid.UUID, by: str | None = None) -> dict:
    """Criteria for every reason to write and every group of treatments among the clinic's services, and the messages they
    still miss. Criteria the admin archived stay archived. With `by`, the criteria that do not exist are made first.
    Nothing is sent to the AI here."""
    sold = {s["code"] for s in own_names(db, tenant_id).services.values()}
    kinds = [code for code, info in segments.TREATMENTS.items() if code in sold and info.outreach and code != "other"]
    language = tenant_lang(get_tenant(db, tenant_id))
    purposes = [p for p in dict.fromkeys(PURPOSES.values()) if p != "package" or patients.has_packages(db, tenant_id)]
    archived = set(db.execute(select(TemplateCriteria.purpose, TemplateCriteria.segment_key).where(
        TemplateCriteria.tenant_id == tenant_id, TemplateCriteria.archived_at.is_not(None))).tuples())
    criteria, groups = 0, []
    for level, key in dict.fromkeys(map(_treatment_group, kinds)):
        missing = []
        for purpose in purposes:
            if (purpose, key) in archived:
                continue
            criteria += 1
            if by:
                _ensure_criteria(db, tenant_id, purpose, level, key, by)
            missing += [(purpose, channel) for channel in TREATMENT_CHANNELS
                        if not _siblings(db, tenant_id, purpose, channel, language, level, key)]
        groups.append({"key": key, "level": level, "missing": missing})
    return {"kinds": kinds, "criteria": criteria, "groups": groups, "left_today": max(AI_REQUESTS_A_DAY - _asked_today(db, tenant_id), 0),
            "ai_on": ai_agent.ai_on(patient_data=False)}


def prepare_set(db: Session, tenant_id: uuid.UUID, key: str, by: str) -> uuid.UUID:
    """Write down what one AI call will be asked: the messages one group still misses. Nothing is sent yet."""
    plan = treatment_plan(db, tenant_id)
    group = next((g for g in plan["groups"] if g["key"] == key and g["missing"]), None)
    if group is None:
        raise TemplateError("There is nothing to draft for this group")
    if not plan["ai_on"]:
        raise TemplateError("The AI is off here. Write the message by hand instead")
    if not plan["left_today"]:
        raise TemplateError(ASKED_TOO_OFTEN)
    batch, own, language = uuid.uuid4(), own_names(db, tenant_id), tenant_lang(get_tenant(db, tenant_id))
    for purpose, channel in group["missing"][:ai_agent.SET_SIZE]:
        spec = build_spec(purpose=purpose, channel=channel, language=language, level=group["level"], key=key, count=1,
                          booking_link=False, own=own)
        db.add(TemplateJob(tenant_id=tenant_id, level=group["level"], segment_key=key, prompt=spec.model_dump(mode="json"),
                           model=get_settings().gemini_model, created_by=by, dropped=[], status="ready", batch_id=batch))
    db.flush()
    return batch


def run_set(db: Session, tenant_id: uuid.UUID, batch_id: uuid.UUID) -> list[TemplateJob]:
    """Send a prepared set in one AI call, once. Each draft is checked like any other."""
    jobs = list(db.scalars(select(TemplateJob).where(TemplateJob.batch_id == batch_id, TemplateJob.tenant_id == tenant_id)
                           .with_for_update()))
    if not jobs:
        raise LookupError("request not found")
    if any(j.status != "ready" for j in jobs):
        raise TemplateError("This request was sent already")
    if not ai_agent.ai_on(patient_data=False):
        raise TemplateError("The AI is off here. Write the message by hand instead")
    specs = [ai_agent.TemplateSpec(**j.prompt) for j in jobs]
    try:
        answers = ai_agent.draft_template_set(specs)
    except Exception as exc:
        log.warning("template drafts failed: %s", type(exc).__name__)
        emit("ai_failed", severity="WARNING", ref=batch_id, error=exc)
        answers = [[] for _ in jobs]
    for job, spec, drafts in zip(jobs, specs, answers, strict=True):
        if drafts:
            _keep(db, job, spec, drafts)
        else:
            job.status = "failed"
    return jobs


def get_criteria(db: Session, tenant_id: uuid.UUID, criteria_id: uuid.UUID) -> TemplateCriteria:
    c = db.get(TemplateCriteria, criteria_id)
    if c is None or c.tenant_id != tenant_id or c.archived_at is not None:
        raise LookupError("criteria not found")
    return c


def rename_criteria(db: Session, tenant_id: uuid.UUID, criteria_id: uuid.UUID, name: str) -> TemplateCriteria:
    c = get_criteria(db, tenant_id, criteria_id)
    c.name = " ".join(name.split())[:80]
    return c


def archive_criteria(db: Session, tenant_id: uuid.UUID, criteria_id: uuid.UUID) -> list[uuid.UUID]:
    """Take the criteria and all their messages out of use. Returns the unsent cards that must get another message."""
    c = get_criteria(db, tenant_id, criteria_id)
    if c.segment_key == segments.UNIVERSAL:
        raise TemplateError("Everyone else falls back on these messages. Stop using single messages instead")
    ids: list[uuid.UUID] = []
    for t in db.scalars(select(MessageTemplate).where(
            MessageTemplate.tenant_id == tenant_id, MessageTemplate.purpose == c.purpose, MessageTemplate.segment_key == c.segment_key,
            MessageTemplate.status.in_(("in_review", "approved"))).with_for_update()).all():
        ids += _retire(db, t)
    c.archived_at = _now()
    db.flush()
    return list(dict.fromkeys(ids))


def patient_traits(db: Session, tenant: Tenant, now: datetime | None = None) -> list[tuple[segments.Traits, bool]]:
    """The traits of every patient who has visited, and whether they are dormant. No name, no id: only for counting."""
    now = now or _now()
    dormant = now - timedelta(days=int(tenant_setting(tenant, "dormant_days")))
    return [(_visit(v, tenant, now).traits, v.last_visit_at < dormant) for v in patients.visit_facts(db, tenant.id, now).values()]


def patients_in(people: list[tuple[segments.Traits, bool]], purpose: str, level: int, key: str) -> int:
    """How many meet the criteria. Win-back messages go to dormant patients, the other ones to anyone who has visited."""
    return sum(segments.fits(t, level, key) for t, dormant in people if dormant or purpose != "reactivation")


def list_criteria(db: Session, tenant_id: uuid.UUID) -> list[TemplateCriteria]:
    rows = db.scalars(select(TemplateCriteria).where(TemplateCriteria.tenant_id == tenant_id, TemplateCriteria.archived_at.is_(None))).all()
    order = list(PURPOSES.values())
    return sorted(rows, key=lambda c: (order.index(c.purpose), c.level, c.segment_key))


def whatsapp_stopped(db: Session, tenant_id: uuid.UUID, language: str) -> list[MessageTemplate]:
    """Messages an admin approved that WhatsApp refused or stopped, or that never reached it: someone has to act. Without a
    WhatsApp number there is nothing to do for those that never left: they wait for it."""
    m, stopped = MessageTemplate, MessageTemplate.wa_status.in_(("error", "rejected", "paused", "disabled"))
    if get_tenant(db, tenant_id).whatsapp_from_number:
        stopped = or_(m.wa_status.is_(None), stopped)
    return list(db.scalars(select(m).where(
        m.tenant_id == tenant_id, m.language == language, m.channel == "whatsapp", m.status == "approved",
        stopped).order_by(m.created_at, m.id)))


def message_counts(db: Session, tenant_id: uuid.UUID, language: str) -> dict[tuple[str, str], list[dict]]:
    """Live messages per criteria: {(purpose, key): [{"channel", "approved", "in_review"}]}."""
    out: dict[tuple[str, str], dict[str, Counter]] = {}
    m = MessageTemplate
    for purpose, key, channel, status, n in db.execute(
            select(m.purpose, m.segment_key, m.channel, m.status, func.count())
            .where(m.tenant_id == tenant_id, m.language == language, m.status.in_(("approved", "in_review")),
                   or_(m.channel != "whatsapp", m.status != "approved", m.wa_status == "approved"))
            .group_by(m.purpose, m.segment_key, m.channel, m.status)):
        out.setdefault((purpose, key), {}).setdefault(channel, Counter())[status] = n
    return {k: [{"channel": ch, "approved": n["approved"], "in_review": n["in_review"]} for ch, n in v.items()] for k, v in out.items()}


def proposals(people: list[tuple[segments.Traits, bool]], have: Collection[str], limit: int = 6) -> list[dict]:
    """Win-back groups that are large enough for their own message and have no criteria yet, largest first."""
    counts = Counter(k for t, dormant in people if dormant for k in segments.ladder(t))
    return [{"level": level, "segment_key": key, "patients": n} for (level, key), n in counts.most_common()
            if n >= OWN_TEMPLATES_FROM and level != 1 and key not in have][:limit]


def example_values(c: TemplateCriteria, tenant: Tenant, own: OwnNames) -> dict[str, str]:
    """The clinic's own name and links with a made-up patient, to show how a message reads. No real patient."""
    f, lang = segments.parse_key(c.level, c.segment_key), tenant_lang(tenant)
    if f.get("service") or f.get("group"):
        f = {**own.kind(f), **{k: v for k, v in f.items() if k not in ("treatment", "category")}}
    of_group = next((k for k, v in own.services.items() if f.get("group") and v["group"] == f["group"]), None)
    service = own.services.get(f.get("service") or of_group or "")
    code = f.get("treatment") or next((k for k, i in segments.TREATMENTS.items() if i.category == f.get("category") and not i.sensitive), None)
    days = {"0-3m": 61, "3-6m": 122, "6-9m": 214, "9-12m": 305, "12m+": 426}[f.get("lapse_window", "6-9m")]
    return {"first_name": "Marie", "clinic_name": tenant.name, "injector_name": own.staff.get(f.get("staff") or "") or "Dr Martin",
            "service_name": (segments.service_name(service["name"], service["code"]) if service else None)
            or ("Soin du visage éclat" if lang == "fr" else "Glow facial"),
            "treatment_name": segments.treatment_name(code, lang), "time_since_visit": segments.time_since(days, lang) or "",
            "booking_link": tenant_setting(tenant, "booking_url") or "https://example.com/book",
            "review_link": tenant_setting(tenant, "review_url") or "https://example.com/review"}


def missing_links(tenant: Tenant) -> list[str]:
    """Links the clinic has not set. A message that uses one is not picked until it has."""
    return [slot for slot, key in (("booking_link", "booking_url"), ("review_link", "review_url")) if not tenant_setting(tenant, key)]


def messages_of(db: Session, c: TemplateCriteria, language: str) -> list[MessageTemplate]:
    return list(db.scalars(select(MessageTemplate).where(
        MessageTemplate.tenant_id == c.tenant_id, MessageTemplate.language == language, MessageTemplate.purpose == c.purpose,
        MessageTemplate.segment_key == c.segment_key).order_by(MessageTemplate.variant, MessageTemplate.version.desc()).limit(500)))


def jobs_of(db: Session, c: TemplateCriteria, limit: int = 10) -> list[TemplateJob]:
    return list(db.scalars(select(TemplateJob).where(
        TemplateJob.tenant_id == c.tenant_id, TemplateJob.segment_key == c.segment_key,
        TemplateJob.prompt["purpose"].astext == c.purpose, TemplateJob.status != "ready")
        .order_by(TemplateJob.created_at.desc()).limit(limit)))


def waiting_cards(db: Session, tenant_id: uuid.UUID) -> int:
    """Cards that found no message."""
    return db.scalar(select(func.count()).select_from(actions.Action).where(
        actions.Action.tenant_id == tenant_id, actions.Action.status == "awaiting_approval",
        actions.Action.block_reason == NO_TEMPLATE, actions.Action.edited.is_(False))) or 0


def in_review(db: Session, tenant_id: uuid.UUID, language: str) -> list[MessageTemplate]:
    m = MessageTemplate
    return list(db.scalars(select(m).where(m.tenant_id == tenant_id, m.language == language, m.status == "in_review")
                           .order_by(m.purpose, m.channel, m.level, m.segment_key, m.variant).limit(500)))


def staff_changes(db: Session, tenant_id: uuid.UUID, language: str, c: TemplateCriteria | None = None, limit: int = 50) -> list:
    """What the clinic's people changed before approving, newest first: (feedback, the template they started from)."""
    f, m = actions.MessageFeedback, MessageTemplate
    q = select(f, m).join(m, m.id == f.template_id).where(f.tenant_id == tenant_id, m.tenant_id == tenant_id, m.language == language, f.decision == "edited")
    if c is not None:
        q = q.where(m.purpose == c.purpose, m.segment_key == c.segment_key)
    return list(db.execute(q.order_by(f.created_at.desc(), f.id).limit(limit)).all())


def totals(db: Session, tenant: Tenant) -> dict:
    """For the list of clinics: messages in use, messages to approve, and cards that found none."""
    n = dict(db.execute(select(MessageTemplate.status, func.count()).where(
        MessageTemplate.tenant_id == tenant.id, MessageTemplate.language == tenant_lang(tenant)).group_by(MessageTemplate.status)).all())
    return {"in_use": n.get("approved", 0), "in_review": n.get("in_review", 0), "waiting_cards": waiting_cards(db, tenant.id)}


def used_counts(db: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """How many messages went out from each template."""
    if not ids:
        return {}
    return dict(db.execute(select(actions.Action.template_id, func.count()).where(
        actions.Action.template_id.in_(ids), actions.Action.status.in_(("sent", "done"))).group_by(actions.Action.template_id)).all())
