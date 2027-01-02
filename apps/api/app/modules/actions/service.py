import logging
import re
import unicodedata
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.events import emit
from app.core.message_rules import HIDDEN, MedicineNamed, has_unfilled_slot, medicine_named
from app.core.tasks import enqueue
from app.modules import audit, patients
from app.modules.actions.models import OPEN_STATUSES, Action, MessageFeedback, Outbox, TodayState
from app.modules.patients import Patient
from app.modules.tenancy import Tenant, get_tenant, sending_paused, tenant_setting, whatsapp_covered_by_sms

log = logging.getLogger(__name__)

KIND_LABELS = {
    "reactivation": "Reactivation", "recall": "Treatment recall",
    "package_expiry": "Package expiring", "service_recovery": "Service recovery",
    "reply_followup": "Follow up on reply", "reply": "Reply to patient",
    "review_request": "Review request", "membership_upsell": "Membership pitch",
    "outreach": "Reach out", "bulk_email": "Campaign",
    "nurture_thanks": "Thank-you after visit", "nurture_reminder": "Treatment due reminder",
    "nurture_followup": "Rebooking follow-up", "nurture_call": "Rebooking call",
}

# The Today list. "outreach" cards come from the one Value + Timing + Urgency score. The three older kinds
# were made by earlier versions of the rules; their sent and completed history stays.
POSITIVE_KINDS = ("review_request", "membership_upsell")
# Treatment-cycle steps. They belong to a client's cycle, not to the dormant list, so they are approved on the
# Nurture page and never shown in Today. Kept in step with nurture.KINDS (a test checks it; nurture imports this
# module, so this module cannot import nurture).
NURTURE_KINDS = ("nurture_thanks", "nurture_reminder", "nurture_followup", "nurture_call")
OUTREACH_KINDS = ("outreach", "recall", "reactivation", "package_expiry", "bulk_email")
SKIP_REASONS = ("wrong_number", "not_interested", "other")
RETRY_AFTER_DAYS = 14  # contacted, no booking: the patient may come back to Today

# Tasks for a person, not messages: a phone call, or a talking point at the next visit.
TASK_CHANNELS = ("call", "in_person")


def urgency(priority: int) -> tuple[str, str]:
    """The badge on a card: how urgent is this patient? (type, label)"""
    if priority >= 80:
        return "critical", "Critical"
    if priority >= 60:
        return "high", "High"
    return "watch", "Watch"


PAUSED = "Messages are paused. Turn them on again to send."


class ActionError(Exception):
    """Raised for rule violations the API turns into 4xx answers."""


# ---------- creation ----------

def choose_channel(p: Patient) -> str:
    if p.sms_opt_in and p.phone:
        return "sms"
    if p.email_opt_in and p.email:
        return "email"
    return "call"


def create_action(db: Session, patient: Patient, kind: str, *, source: str = "rules", priority: int = 0,
                  badge_type: str | None = None, badge_label: str | None = None, context: str = "",
                  variant: str = "standard", channel: str | None = None, cooldown_days: int | None = None,
                  score: int | None = None, reason: str = "", listed_on: date | None = None,
                  meta: dict | None = None) -> Action | None:
    """Create one action. Returns None when an open or recent action of the same kind already exists, or the patient
    is anonymised."""
    if patient.anonymised_at is not None:
        return None
    cooldown = get_settings().action_cooldown_days if cooldown_days is None else cooldown_days
    if source == "rules":
        recent = db.scalar(select(func.count()).select_from(Action).where(
            Action.patient_id == patient.id, Action.kind == kind,
            Action.created_at >= datetime.now(timezone.utc) - timedelta(days=cooldown)))
        if recent:
            return None
    if badge_type is None or badge_label is None:
        badge_type, badge_label = urgency(priority)
    a = Action(tenant_id=patient.tenant_id, patient_id=patient.id, kind=kind, source=source, variant=variant,
               badge_type=badge_type, badge_label=badge_label, channel=channel or choose_channel(patient),
               priority=priority, context=context, action_text=KIND_LABELS.get(kind, kind),
               score=score, reason=reason, listed_on=listed_on, meta=meta or {})
    try:
        with db.begin_nested():
            db.add(a)
            db.flush()
    except IntegrityError:
        return None  # an open action of this kind already exists
    audit.record(db, patient.tenant_id, "action_created", f"{KIND_LABELS.get(kind, kind)} suggested",
                 status="queued", patient_id=patient.id, action_id=a.id, meta={"source": source})
    return a


CHANNEL_NAMES = {"sms": "text message", "email": "email", "whatsapp": "WhatsApp message", "call": "phone call"}
SWITCHABLE = ("sms", "email", "whatsapp", "call")
WHATSAPP_REASONS = {"no_whatsapp_consent": "No WhatsApp consent", "no_phone_number": "No mobile number",
                    "whatsapp_us_number": "Not delivered to US numbers"}


def whatsapp_needs_own_consent(tenant: Tenant, phone: str | None = None) -> bool:
    """In France each channel needs its own yes, so consent to texts never covers WhatsApp there: not for a clinic in
    France, and not for a French number of another clinic."""
    return tenant.timezone == "Europe/Paris" or (phone or "").startswith("+33")


def whatsapp_block(p: Patient, tenant: Tenant) -> str | None:
    """Why we may not start a WhatsApp conversation with this patient (a key of WHATSAPP_REASONS), or None."""
    agreed = p.whatsapp_opt_in
    if agreed is None:  # nobody asked. A "no" is never covered
        agreed = (whatsapp_covered_by_sms(tenant) and not whatsapp_needs_own_consent(tenant, p.phone)
                  and p.sms_opt_in and p.sms_opted_out_at is None)
    if p.whatsapp_opted_out_at is not None or not agreed:
        return "no_whatsapp_consent"
    if not p.phone:
        return "no_phone_number"
    # Since April 2025 Meta does not deliver marketing messages to US numbers (Twilio error 63049). Canada is not concerned.
    return "whatsapp_us_number" if patients.is_us_number(p.phone) else None


def channel_options(p: Patient | None, tenant: Tenant) -> list[dict]:
    """Which ways staff can reach this patient, and why a way is not available (consent first). WhatsApp is listed only
    for a clinic that has a WhatsApp sender."""
    if p is None:
        return []
    sms_reason = ("Patient opted out of texts" if p.sms_opted_out_at else
                  "No text-message consent" if not p.sms_opt_in else "No mobile number" if not p.phone else None)
    email_reason = "No email consent" if not p.email_opt_in else "No email address" if not p.email else None
    call_reason = None if p.phone else "No phone number"
    wa_reason = WHATSAPP_REASONS.get(whatsapp_block(p, tenant) or "")
    whatsapp = [{"key": "whatsapp", "label": "WhatsApp", "available": wa_reason is None, "reason": wa_reason}] if tenant.whatsapp_from_number else []
    return [{"key": "sms", "label": "Text", "available": sms_reason is None, "reason": sms_reason},
            {"key": "email", "label": "Email", "available": email_reason is None, "reason": email_reason}, *whatsapp,
            {"key": "call", "label": "Call", "available": call_reason is None, "reason": call_reason}]


# Cards our system starts. Their texts and emails must come from an approved template, or be typed by staff.
# The others (answers to a patient, campaigns, staff texts) are written by a person or handled on their own path.
TEMPLATE_SOURCES = ("rules", "manual", "nurture")
TEMPLATE_POOL = "template-pool"  # Action.ai_model of a card that was filled from the template pool
NO_MESSAGE = "No approved message for this patient yet. Write your own text, or call them."
MESSAGE_LIMIT = 1000
EMAIL_LIMIT = 3000  # an email template may hold 1500 characters, before the details and the sign-off


def needs_template(action: Action) -> bool:
    return action.source in TEMPLATE_SOURCES and action.channel in MESSAGE_CHANNELS


def uses_template(action: Action) -> bool:
    """Does an approved wording go out here? Our own cards, and a WhatsApp campaign: WhatsApp takes no other words."""
    return needs_template(action) or (action.source == "campaign" and action.channel == "whatsapp")


def has_draft(action: Action, channel: str) -> bool:
    """Is there a text for this channel that may go out? A text or email of ours counts only with its template."""
    if action.edited and channel == action.channel and action.draft_body:
        return True  # what staff typed
    d = (action.drafts or {}).get(channel)
    if not d:
        return False
    return channel not in MESSAGE_CHANNELS or action.source not in TEMPLATE_SOURCES or bool(d.get("template_id"))


# Why staff changed a message. "personal" is about this one patient, so the wording itself is never kept.
EDIT_REASONS = ("tone", "length", "wrong", "personal", "other")

# Small words inside names ("Le Gall", "van der Berg"). Taken out alone, they would spoil the rest of the text.
NAME_PARTICLES = {"de", "del", "della", "der", "des", "di", "du", "la", "las", "le", "les", "los", "van", "von", "zu"}


# Email addresses, and anything that opens a page: with a scheme, "www.", an IP address or a plain domain, or a loose
# "?guest=...". Each with all that follows it up to the next space. "merci.Nous" goes too: better a gap than a detail.
_LINK = re.compile(r"\S*@\S+|\w+://\S+|www\.\S+|[?&]\w+=\S*|(?<![\w-])(?:\d{1,3}(?:\.\d{1,3}){3}[:/?#]\S*"
                   r"|(?:[\w-]+\.)+(?:[^\W\d_]{2,}|xn--)\S*)", re.IGNORECASE)
_LINK_END = ".,;:!?…)]}>\"'»”’"  # belongs to the sentence, not to the link
_INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")  # copied along from a web page, and it would split a name


def _without_links(text: str, own: dict[str, str]) -> str:
    """Every link goes out whole, so nothing that hangs on one (?guest=...) is left behind. Only a link that is exactly one
    of the clinic's own (`own`: link -> its place) is turned back into its place."""
    def swap(m: re.Match) -> str:
        found = m.group(0)
        link = found.rstrip(_LINK_END)
        return own.get(found) or own.get(link, HIDDEN) + found[len(link):]
    return _LINK.sub(swap, text)


_LETTERS = str.maketrans("øØłŁđĐ", "oOlLdD")  # accents that Unicode does not take apart
_PAIRS = {"oe": "(?:œ|oe)", "ae": "(?:æ|ae)", "ss": "(?:ß|ss)"}  # one letter or two


def _plain(text: str) -> str:
    """The text without accents, letter for letter: a match here has the same position in the text itself."""
    text = text.translate(_LETTERS)
    parts = [unicodedata.normalize("NFD", c) for c in text]
    return "".join(p[0] if len(p) > 1 and unicodedata.combining(p[1]) else c for p, c in zip(parts, text, strict=True))


def takes_feedback(a: Action) -> bool:
    """Is a change to this card feedback on a template? Not when staff wrote the text from nothing, or answer a patient."""
    return a.template_id is not None and needs_template(a)


def without_details(db: Session, a: Action, patient: Patient, text: str | None) -> str | None:
    """A text staff changed, with the details we had put in turned back into places, and the patient's name, email
    addresses, links and long numbers taken out. The name is found with or without accents, whole or in part. A misspelled
    name, or anything else staff wrote about the patient, is not found: that is why staff choose to share a text."""
    if not text:
        return text
    draft = (a.drafts or {}).get(a.channel) or {}
    values = {s: v for s, v in ((draft.get("made") or {}).get("details") or {}).items() if v}
    tenant = get_tenant(db, a.tenant_id)
    own = {v: f"{{{s}}}" for s in ("booking_link", "review_link")
           for v in (values.pop(s, None), tenant_setting(tenant, s.replace("link", "url"))) if v}
    if patient.first_name:
        values.setdefault("first_name", patient.first_name)
    if a.channel == "email" and "\n\n" in (draft.get("body") or ""):  # our code adds the sign-off to every email
        text = text.removesuffix("\n\n" + draft["body"].rsplit("\n\n", 1)[1])
    names = [patient.last_name or ""]
    for name in (patient.first_name or "", patient.last_name or ""):
        names += [w for w in re.split(r"[\W_]+", name) if len(w) > 1 and w.lower() not in NAME_PARTICLES]
    places: dict[tuple[str, ...], str] = {}
    for value, place in [(v, f"{{{s}}}") for s, v in values.items()] + [(n, HIDDEN) for n in names]:
        words = tuple(re.split(r"[\s'’-]+", _plain(unicodedata.normalize("NFC", value)).lower().strip()))
        if any(words):
            places.setdefault(words, place)
    text = _without_links(unicodedata.normalize("NFC", _INVISIBLE.sub("", text)), own)  # first: a link may hold a detail
    # Longest first, so a full name wins over a part of it. "Marie-Claire" also finds "Marie Claire".
    for words, place in sorted(places.items(), key=lambda x: -len(" ".join(x[0]))):
        name = r"[\s'’_-]+".join(re.escape(w.replace("œ", "oe").replace("æ", "ae").replace("ß", "ss")) for w in words)
        name = re.sub("oe|ae|ss", lambda m: _PAIRS[m.group(0)], name)
        for m in reversed(list(re.finditer(rf"\{{[a-z_]+\}}|(?<![^\W\d_])({name})(?![^\W\d_])", _plain(text), re.IGNORECASE))):
            if m.group(1):  # not a place that is there already
                text = text[:m.start()] + place + text[m.end():]
    return re.sub(r"\+?\(?\d(?:[\s()./·‑–—-]{0,3}\d){6,}", HIDDEN, text).strip()


def record_feedback(db: Session, a: Action, decision: str, template_id: uuid.UUID | None = None, *, reason: str | None = None,
                    share: bool = False) -> None:
    """Remember what staff did with a suggested message. One row per card and template: the last decision counts.

    The new wording is kept only when staff chose to `share` it. A card whose send failed is approved again, often with no
    new answer, so what staff said the first time still counts: "personal" stays personal whatever comes later."""
    ref = template_id or a.template_id
    if ref is None or not needs_template(a):
        return
    row = {"decision": decision, "reason": reason, "subject": None, "body": None}
    f = MessageFeedback
    before = db.execute(select(f.decision, f.reason, f.subject, f.body).where(f.action_id == a.id, f.template_id == ref)).first()
    if before and before.reason == "personal":  # also when another message was on the card in between
        row["reason"] = "personal"
    if decision == "edited":
        if before and before.decision == "edited" and reason is None:
            row["reason"] = before.reason
        if row["reason"] != "personal" and (share or (before and before.body)):
            patient = db.get(Patient, a.patient_id)
            new = {"subject": (without_details(db, a, patient, a.draft_subject) or "")[:200] or None, "body": without_details(db, a, patient, a.draft_body)}
            if share or (new["subject"], new["body"]) == (before.subject, before.body):  # shared before, and still the same text
                row |= new
    db.execute(insert(MessageFeedback).values(id=uuid.uuid4(), tenant_id=a.tenant_id, action_id=a.id, template_id=ref, **row)
               .on_conflict_do_update(index_elements=["action_id", "template_id"], set_={**row, "created_at": func.now()}))


def feedback_counts(db: Session, template_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    """{template: {"used": 8, "edited": 2, "swapped": 1}}"""
    out: dict[uuid.UUID, dict[str, int]] = {}
    f = MessageFeedback
    for ref, decision, n in db.execute(select(f.template_id, f.decision, func.count()).where(f.template_id.in_(template_ids))
                                       .group_by(f.template_id, f.decision)):
        out.setdefault(ref, {})[decision] = n
    return out


def how_made(action: Action, channel: str) -> dict | None:
    """Where the text on a card comes from: the criteria that matched, who wrote the wording, and the details our code put
    in. None for texts that are not from a template. Never the template itself: clinics do not see the pool."""
    if channel == action.channel and action.edited:
        return {"edited": True}
    return ((action.drafts or {}).get(channel) or {}).get("made")


def _set_template(action: Action, draft: dict | None) -> None:
    ref = (draft or {}).get("template_id")
    action.template_id, action.template_level = (uuid.UUID(ref), draft.get("level")) if ref else (None, None)


def use_draft(action: Action, channel: str) -> bool:
    """Show the stored draft for `channel` on the card. False when that draft was never written."""
    d = (action.drafts or {}).get(channel)
    if not d:
        return False
    _set_template(action, d)
    if channel in ("sms", "whatsapp"):
        action.draft_body, action.draft_subject, action.call_script = d.get("body"), None, None
    elif channel == "email":
        action.draft_body, action.draft_subject, action.call_script = d.get("body"), d.get("subject"), None
    else:
        action.draft_body, action.draft_subject, action.call_script = d.get("summary"), None, d.get("script")
    action.channel = channel
    return True


# The first ticked one is the message staff can edit. WhatsApp comes last: its wording is fixed.
ORDER = ("sms", "email", "whatsapp", "call")
MESSAGE_CHANNELS = ("sms", "email", "whatsapp")


def selected_channels(a: Action) -> list[str]:
    return [c for c in ORDER if c in (a.channels or [a.channel])]


def set_channels(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, channels: list[str],
                 user_email: str) -> Action:
    """Staff ticked one or more of Text / Email / WhatsApp / Call on a card. Uses the drafts already on it.

    Raises LookupError("no draft") when one is missing; the caller then looks for a template and calls again.
    """
    a = _load(db, tenant_id, action_id, lock=True)
    if a.status != "awaiting_approval":
        raise ActionError(f"Action is {a.status}, not awaiting approval")
    wanted = [c for c in ORDER if c in set(channels)]
    if not wanted or a.channel not in SWITCHABLE or len(wanted) != len(set(channels)):
        raise ActionError("Pick at least one way to reach the patient")
    patient = db.get(Patient, a.patient_id)
    options = {o["key"]: o for o in channel_options(patient, get_tenant(db, tenant_id))}
    for c in wanted:
        if c not in options:
            raise ActionError("WhatsApp is not connected")
        if not options[c]["available"]:
            raise ActionError(options[c]["reason"])
    if not all(has_draft(a, c) for c in wanted):
        raise LookupError("no draft")
    primary = next((c for c in wanted if c in MESSAGE_CHANNELS), "call")
    if wanted == selected_channels(a) and primary == a.channel:
        return a
    use_draft(a, primary)
    a.channels, a.edited = wanted, False
    a.action_text = f"{KIND_LABELS.get(a.kind, a.kind)} by {' + '.join(CHANNEL_NAMES[c] for c in wanted)}"
    audit.record(db, tenant_id, "channel_changed", f"{' + '.join(CHANNEL_NAMES[c] for c in wanted)}",
                 actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=a.id)
    db.flush()
    return a


def switch_channel(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, channel: str, user_email: str) -> Action:
    """One channel only (the single-choice form of set_channels)."""
    return set_channels(db, tenant_id, action_id, [channel], user_email)


def _linked_copy(db: Session, a: Action, channel: str, user_email: str, *, approved: bool) -> Action:
    """The same outreach on another channel. It goes through the normal send checks (consent, quiet hours)."""
    c = Action(tenant_id=a.tenant_id, patient_id=a.patient_id, kind=a.kind, source=a.source, variant=a.variant,
               badge_type=a.badge_type, badge_label=a.badge_label, channel=channel, priority=a.priority,
               context=a.context, action_text=f"{KIND_LABELS.get(a.kind, a.kind)} by {CHANNEL_NAMES[channel]}",
               drafts=a.drafts, channels=[channel], sentiment=a.sentiment, ai_model=a.ai_model,
               ai_fallback=a.ai_fallback, status="awaiting_approval", score=a.score, reason=a.reason,
               listed_on=a.listed_on, meta=a.meta or {})
    use_draft(c, channel)
    try:
        with db.begin_nested():
            db.add(c)
            db.flush()
    except IntegrityError:
        raise ActionError(f"An open {CHANNEL_NAMES[channel]} for this patient already exists") from None
    if approved:
        c.status, c.approved_by, c.approved_at = "approved", user_email, datetime.now(timezone.utc)
        c.send_id = a.send_id  # one contact for the weekly limit, however many channels
        db.add(Outbox(tenant_id=c.tenant_id, action_id=c.id, kind="send"))
        record_feedback(db, c, "used")
    return c


def send_card(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, user_email: str,
              body: str | None = None, subject: str | None = None, why: str | None = None, share: bool = False,
              confirm_medicine: bool = False) -> dict:
    """Send a card on every message channel ticked on it; a ticked Call becomes a call task for staff."""
    a = _load(db, tenant_id, action_id, lock=True)
    chosen = selected_channels(a)
    messages = [c for c in chosen if c in MESSAGE_CHANNELS]
    if not messages:
        raise ActionError("Calls are completed with 'Mark as called'")
    if a.channel != messages[0]:
        use_draft(a, messages[0])
    approve(db, tenant_id, action_id, user_email, body, subject, why, share, confirm_medicine)
    for extra in messages[1:]:
        _linked_copy(db, a, extra, user_email, approved=True)
    call_task = "call" in chosen
    if call_task:
        _linked_copy(db, a, "call", user_email, approved=False)
    a.channels = [messages[0]]
    db.flush()
    return {"sent": messages, "call_task": call_task}


BULK_LIMIT = 200
BOTH = ("sms", "email")  # what the bulk choice "text + email" sends


def _awaiting(db: Session, tenant_id: uuid.UUID, ids: list[uuid.UUID] | None) -> list[Action]:
    stmt = select(Action).where(Action.tenant_id == tenant_id, Action.status == "awaiting_approval")
    if ids is not None:  # an empty list means nobody, not everybody
        stmt = stmt.where(Action.id.in_(ids))
    return list(db.scalars(stmt.order_by(Action.priority.desc(), Action.created_at).limit(BULK_LIMIT)))


def bulk_preview(db: Session, tenant_id: uuid.UUID, ids: list[uuid.UUID] | None = None) -> dict:
    """How many waiting patients each bulk button would reach (consent checked)."""
    rows = _awaiting(db, tenant_id, ids)
    pats = {p.id: p for p in db.scalars(select(Patient).where(Patient.id.in_([a.patient_id for a in rows])))}
    tenant, out = get_tenant(db, tenant_id), {"total": len(rows), "sms": 0, "email": 0, "whatsapp": 0, "both": 0}
    for a in rows:
        if a.channel not in SWITCHABLE:
            continue
        ok = [o["key"] for o in channel_options(pats.get(a.patient_id), tenant) if o["available"] and o["key"] in MESSAGE_CHANNELS
              and (a.ai_model != TEMPLATE_POOL or has_draft(a, o["key"]))]
        for k in ok:
            out[k] += 1
        out["both"] += 1 if set(ok) & set(BOTH) else 0
    return out


def bulk_send(db: Session, tenant_id: uuid.UUID, channel: str, user_email: str, *,
              ids: list[uuid.UUID] | None = None, write_draft=None) -> dict:
    """Send every waiting card (or the ticked ones) as text, email, WhatsApp, or text and email. `both` sends each patient every
    message channel they allow. Patients without consent are skipped and stay on the list.
    `write_draft(action)` looks for the drafts a card misses. With `both`, a channel that still has none is left out."""
    if channel not in (*MESSAGE_CHANNELS, "both"):
        raise ActionError("Bulk send is for messages")
    tenant = get_tenant(db, tenant_id)
    if channel == "whatsapp" and not tenant.whatsapp_from_number:
        raise ActionError("WhatsApp is not connected")
    sent, messages, skipped = 0, 0, {}
    for a in _awaiting(db, tenant_id, ids):
        try:
            with db.begin_nested():
                if a.channel not in SWITCHABLE:
                    raise ActionError("Talking point for staff, not a message")
                patient = db.get(Patient, a.patient_id)
                ok = [o for o in channel_options(patient, tenant) if o["key"] in MESSAGE_CHANNELS]
                if channel == "both":
                    wanted = [o["key"] for o in ok if o["available"] and o["key"] in BOTH]
                    if not wanted:
                        raise ActionError("No text or email consent")
                else:
                    o = next(o for o in ok if o["key"] == channel)
                    if not o["available"]:
                        raise ActionError(o["reason"])
                    wanted = [channel]
                if write_draft is not None and not all(has_draft(a, c) for c in wanted):
                    write_draft(a)
                wanted = [c for c in wanted if has_draft(a, c)]
                if not wanted:
                    raise ActionError("No approved message yet")
                set_channels(db, tenant_id, a.id, wanted, user_email)
                messages += len(send_card(db, tenant_id, a.id, user_email)["sent"])
            sent += 1
        except (ActionError, MedicineNamed) as exc:  # bulk never answers "send anyway" for a person
            skipped[str(exc)] = skipped.get(str(exc), 0) + 1
    if sent:
        audit.record(db, tenant_id, "bulk_send", f"{messages} messages to {sent} patients approved in bulk",
                     status="sent", actor_type="user", actor_id=user_email, meta={"channel": channel, "skipped": skipped})
    return {"sent": sent, "messages": messages,
            "skipped": [{"reason": r, "count": n} for r, n in sorted(skipped.items(), key=lambda x: -x[1])]}


def request_analysis(action_ids: list[uuid.UUID], *, again: bool = False) -> None:
    """Ask the worker to prepare each card's message. Call after the transaction has committed. `again`: the card was
    prepared before. Cloud Tasks refuses a task name it has seen, so it gets a new one."""
    for aid in action_ids:
        name = f"ai-{aid}-{uuid.uuid4().hex[:6]}" if again else f"ai-{aid}"
        enqueue(get_settings().queue_ai, "/internal/ai/analyze", {"action_id": str(aid)}, task_id=name)


def apply_draft(db: Session, action: Action, *, action_text: str, body: str | None, subject: str | None,
                call_script: str | None, sentiment: str | None, channel: str | None, model: str, fallback: bool,
                drafts: dict | None = None) -> None:
    action.action_text = action_text
    action.draft_body, action.draft_subject, action.call_script = body, subject, call_script
    if drafts is not None:
        action.drafts = drafts
    action.sentiment, action.ai_model, action.ai_fallback = sentiment, model, fallback
    if channel in SWITCHABLE:
        action.channel = channel
    _set_template(action, (drafts or {}).get(action.channel))
    action.status = "awaiting_approval"
    from_pool = model == TEMPLATE_POOL
    what = "Draft ready for review" if not from_pool else "Message ready for review" if body else "No approved message fits yet"
    audit.record(db, action.tenant_id, "ai_draft", what, status="queued", patient_id=action.patient_id,
                 action_id=action.id, meta={"model": model, "fallback": fallback})


# ---------- human decisions ----------

def _load(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, lock: bool = False) -> Action:
    stmt = select(Action).where(Action.id == action_id, Action.tenant_id == tenant_id)
    a = db.scalar(stmt.with_for_update() if lock else stmt)
    if a is None:
        raise LookupError("action not found")
    return a


def get_action_for_tenant(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID) -> Action:
    return _load(db, tenant_id, action_id, lock=True)


def approve(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, user_email: str,
            body: str | None = None, subject: str | None = None, why: str | None = None, share: bool = False,
            confirm_medicine: bool = False) -> Action:
    """Approve, optionally with edits. Writes the outbox row in the same transaction."""
    a = _load(db, tenant_id, action_id, lock=True)
    if a.status != "awaiting_approval":
        raise ActionError(f"Action is {a.status}, not awaiting approval")
    if a.channel in TASK_CHANNELS:
        raise ActionError("This task is completed with 'mark as done', not sent")
    tenant = get_tenant(db, tenant_id)
    if sending_paused(tenant):
        raise ActionError(PAUSED)
    patient = db.get(Patient, a.patient_id)
    if body is not None and body.strip() != (a.draft_body or "").strip():
        limit = EMAIL_LIMIT if a.channel == "email" else MESSAGE_LIMIT
        if not body.strip() or len(body) > limit:
            raise ActionError(f"Message must be 1 to {limit} characters")
        if a.channel == "whatsapp" and needs_template(a):
            raise ActionError("A WhatsApp message goes out exactly as approved. Pick another message, or send a text or an email to write your own")
        a.draft_body, a.edited = body.strip(), True
        audit.record(db, tenant_id, "edit", "message edited before sending",
                     actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=a.id)
    if subject is not None and a.channel == "email" and subject.strip()[:200] != (a.draft_subject or ""):
        a.draft_subject, a.edited = subject.strip()[:200], True
    if needs_template(a):
        _check_text(db, a)
    if not a.draft_body:
        raise ActionError("There is no message to send")
    medicine = None if needs_template(a) or a.kind != "reply" else medicine_named(a.draft_body, ignore=tenant.name)
    if medicine:
        if not confirm_medicine:
            raise MedicineNamed(medicine)
        audit.record(db, tenant_id, "medicine_confirmed", f"Sent with a medicine name ({medicine})",
                     actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=a.id)
    a.status, a.approved_by, a.approved_at = "approved", user_email, datetime.now(timezone.utc)
    a.send_id = uuid.uuid4()
    record_feedback(db, a, "edited" if a.edited else "used", reason=why if a.edited else None, share=share)
    a.block_reason = None  # a card that came back after an error is being tried again
    row = db.scalar(select(Outbox).where(Outbox.action_id == a.id, Outbox.kind == "send"))
    if row is None:
        db.add(Outbox(tenant_id=tenant_id, action_id=a.id, kind="send"))
    else:  # one outbox row per action: send it again
        row.status, row.run_at, row.dispatched_at, row.last_error = "pending", None, None, None
        row.attempts += 1
    audit.record(db, tenant_id, "approval", f"{a.channel.upper()} approved",
                 status="sent", actor_type="user", actor_id=user_email, patient_id=patient.id, action_id=a.id)
    db.flush()
    return a


def _check_text(db: Session, a: Action) -> None:
    """A message we start: from an approved template or typed by staff, with nothing in it that may not go out."""
    if a.template_id is None and not a.edited:
        raise ActionError(NO_MESSAGE)
    text = f"{a.draft_subject or ''}\n{a.draft_body or ''}"
    medicine = medicine_named(text, ignore=get_tenant(db, a.tenant_id).name)
    if medicine:
        raise ActionError(f"Take out \"{medicine}\": a message may not name a prescription medicine")
    if has_unfilled_slot(text):
        raise ActionError("Replace the text in curly braces before sending")


def back_to_review(db: Session, a: Action) -> None:
    """An approved message that did not go out and needs a new text: staff will see and approve it again."""
    a.status, a.approved_by, a.approved_at, a.edited = "pending_ai", None, None, False
    db.flush()


def hold(db: Session, a: Action) -> None:
    """Messages are paused. An approved card goes back to staff with its text. A campaign message is cancelled:
    it has no card, so the campaign is sent again."""
    if a.campaign_id:
        a.status, a.block_reason, a.completed_at = "blocked", "sending_paused", datetime.now(timezone.utc)
    else:
        a.status, a.approved_by, a.approved_at = "awaiting_approval", None, None
    audit.record(db, a.tenant_id, "held", "Not sent, messages are paused", patient_id=a.patient_id,
                 action_id=a.id)
    db.flush()


def hold_approved(db: Session, tenant_id: uuid.UUID) -> int:
    """Stop every message that is approved but not sent yet."""
    waiting = db.scalars(select(Action).where(Action.tenant_id == tenant_id, Action.status == "approved")
                         .with_for_update()).all()
    for a in waiting:
        hold(db, a)
    return len(waiting)


def skip(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, user_email: str, reason: str | None = None) -> Action:
    a = _load(db, tenant_id, action_id, lock=True)
    if a.status != "awaiting_approval":
        raise ActionError(f"Action is {a.status}, not awaiting approval")
    if a.kind == "outreach" and reason not in SKIP_REASONS:
        raise ActionError("Say why: wrong number, not interested or other")
    if reason is not None and reason not in SKIP_REASONS:
        raise ActionError("Unknown skip reason")
    _skip(db, a, user_email, reason)
    return a


def _skip(db: Session, a: Action, user_email: str, reason: str | None) -> None:
    a.status, a.skipped_by, a.completed_at = "skipped", user_email, datetime.now(timezone.utc)
    a.skip_reason = reason
    why = f" ({reason.replace('_', ' ')})" if reason else ""
    audit.record(db, a.tenant_id, "skip", f"action skipped{why}", actor_type="user", actor_id=user_email,
                 patient_id=a.patient_id, action_id=a.id, meta={"reason": reason})


def restore(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, user_email: str) -> None:
    """Take a patient off Skipped. They can be chosen for Today again at the next fill."""
    a = _load(db, tenant_id, action_id, lock=True)
    if a.status != "skipped" or a.skip_reason is None or a.restored_at is not None:
        raise ActionError("This patient is not on the skipped list")
    now = datetime.now(timezone.utc)
    for old in db.scalars(select(Action).where(Action.tenant_id == tenant_id, Action.patient_id == a.patient_id,
                                               Action.status == "skipped", Action.skip_reason.is_not(None),
                                               Action.restored_at.is_(None))):
        old.restored_at = now
    audit.record(db, tenant_id, "restore", "taken off the skipped list", actor_type="user",
                 actor_id=user_email, patient_id=a.patient_id, action_id=a.id)


CALL_OUTCOMES = {"reached", "no_answer", "left_voicemail", "booked", "declined", "flagged", "wrong_number", "not_interested"}


def mark_called(db: Session, tenant_id: uuid.UUID, action_id: uuid.UUID, user_email: str, outcome: str = "reached",
                note: str = "") -> Action:
    if outcome not in CALL_OUTCOMES:
        raise ActionError("Unknown call outcome")
    a = _load(db, tenant_id, action_id, lock=True)
    if a.channel not in TASK_CHANNELS or a.status != "awaiting_approval":
        raise ActionError("This is not an open task")
    now = datetime.now(timezone.utc)
    note = note.strip()[:500]
    if note:  # what the front desk wrote about the call, shown on the card (not in the audit log: it may hold details)
        a.meta = {**(a.meta or {}), "call_note": note}
    if a.kind == "nurture_call" and outcome == "no_answer":  # the call card stays open to try again
        a.attempts, a.attempted_at, a.call_outcome = (a.attempts or 0) + 1, now, outcome
        audit.record(db, tenant_id, "call_attempt", f"called, no answer (try {a.attempts})",
                     status="done", actor_type="user", actor_id=user_email, patient_id=a.patient_id, action_id=a.id,
                     meta={"outcome": outcome})
        return a
    if a.kind == "outreach":
        if outcome == "no_answer":  # no one was reached: the patient stays on Today and the card shows the attempt
            a.attempts, a.attempted_at, a.call_outcome = (a.attempts or 0) + 1, now, outcome
            audit.record(db, tenant_id, "call_attempt", f"called, no answer (try {a.attempts})",
                         status="done", actor_type="user", actor_id=user_email, patient_id=a.patient_id, action_id=a.id,
                         meta={"outcome": outcome})
            return a
        if outcome in ("wrong_number", "not_interested"):  # leaves Today and does not come back by itself
            a.call_outcome = outcome
            _skip(db, a, user_email, outcome)
            return a
    elif outcome in ("wrong_number", "not_interested"):
        raise ActionError("Unknown call outcome")
    a.status, a.call_outcome, a.completed_at = "done", outcome, now
    a.sent_at = a.completed_at
    if outcome == "booked":
        a.booked_at = now
    what = "flagged for the next visit" if a.channel == "in_person" else f"call completed ({outcome.replace('_', ' ')})"
    audit.record(db, tenant_id, "call_done", f"{what}",
                 status="sent", actor_type="user", actor_id=user_email, patient_id=a.patient_id, action_id=a.id,
                 meta={"outcome": outcome})
    return a


def resolve_followup(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID, user_email: str) -> int:
    """Staff dealt with a patient's reply that needed a person. Closes the open card so the agent can answer again.
    Returns how many cards were closed (0 when there is nothing to resolve)."""
    rows = db.scalars(select(Action).where(
        Action.tenant_id == tenant_id, Action.patient_id == patient_id, Action.kind == "reply_followup",
        Action.status == "awaiting_approval").with_for_update()).all()
    now = datetime.now(timezone.utc)
    for a in rows:
        a.status, a.call_outcome, a.completed_at = "done", "resolved", now
        audit.record(db, tenant_id, "escalation_resolved", "marked resolved",
                     status="done", actor_type="user", actor_id=user_email, patient_id=a.patient_id, action_id=a.id)
    return len(rows)


def record_staff_message(db: Session, patient: Patient, body: str, user_email: str, channel: str = "sms") -> Action:
    """Keep a record of a text a staff member typed and sent by hand. It is already done, so it never blocks
    the one-open-action rule. Open reply drafts and 'needs a person' cards are closed: a person has answered."""
    now = datetime.now(timezone.utc)
    a = Action(tenant_id=patient.tenant_id, patient_id=patient.id, kind="staff_message", source="staff", channel=channel,
               status="done", badge_type="watch", badge_label="Watch", draft_body=body, action_text="Text typed by staff",
               approved_by=user_email, approved_at=now, sent_at=now, completed_at=now)
    db.add(a)
    close_reply_cards(db, patient, user_email)
    db.flush()
    return a


def close_reply_cards(db: Session, patient: Patient, by: str) -> None:
    """A person has answered the patient: the AI draft and the 'needs a person' card have done their job."""
    for old in db.scalars(select(Action).where(Action.tenant_id == patient.tenant_id, Action.patient_id == patient.id,
                                               Action.kind == "reply", Action.status == "awaiting_approval").with_for_update()):
        old.status, old.skipped_by, old.completed_at = "skipped", by, datetime.now(timezone.utc)
    resolve_followup(db, patient.tenant_id, patient.id, by)


# ---------- outbox dispatcher ----------

def dispatch_outbox(db: Session, limit: int = 50) -> int:
    """Submit pending outbox rows to the outreach queue. Safe to run in parallel (SKIP LOCKED)."""
    # Rows due first: a bulk campaign spaces its sends with run_at, and the nearest batch must not wait behind a later one.
    rows = db.scalars(select(Outbox).where(Outbox.status == "pending")
                      .order_by(func.coalesce(Outbox.run_at, Outbox.created_at), Outbox.created_at)
                      .limit(limit).with_for_update(skip_locked=True)).all()
    done = 0
    for row in rows:
        try:
            enqueue(get_settings().queue_outreach, "/internal/outreach/send", {"action_id": str(row.action_id)},
                    task_id=f"send-{row.action_id}-{row.attempts}", run_at=row.run_at)
            row.status, row.dispatched_at = "dispatched", datetime.now(timezone.utc)
            done += 1
        except Exception as exc:  # leave pending; the next tick retries
            row.attempts += 1
            row.last_error = str(exc)[:500]
            log.exception("outbox dispatch failed for %s", row.id)
            emit("dispatch_failed", tenant_id=row.tenant_id, ref=row.action_id, error=exc)
    db.flush()
    return done


def reschedule_send(db: Session, action: Action, run_at: datetime) -> None:
    """Quiet hours: put the send back on the outbox for later."""
    row = db.scalar(select(Outbox).where(Outbox.action_id == action.id, Outbox.kind == "send"))
    if row:
        row.status, row.run_at = "pending", run_at
        row.attempts += 1  # new Cloud Tasks name: finished task names cannot be reused


# ---------- state changes used by outreach and webhooks ----------

def get_action(db: Session, action_id: uuid.UUID) -> Action | None:
    return db.get(Action, action_id)


def mark_sent(db: Session, action: Action) -> None:
    action.status, action.sent_at = "sent", datetime.now(timezone.utc)


NOT_CONFIRMED = "not_confirmed"


def mark_unconfirmed(db: Session, action: Action, channel: str) -> None:
    """The provider gave no clear answer, so the patient may have the message. The card keeps counting as sent and does not
    come back, because one click there could send it twice. Staff see that it is not certain and can ask the patient."""
    action.block_reason = NOT_CONFIRMED
    audit.record(db, action.tenant_id, NOT_CONFIRMED, f"{channel} not confirmed: it may have been delivered, and is not sent again",
                 status="escalated", patient_id=action.patient_id, action_id=action.id)


def confirm_sent(db: Session, action_id: uuid.UUID | None) -> None:
    """A receipt settled what became of an unconfirmed message."""
    action = db.get(Action, action_id) if action_id else None
    if action is not None and action.block_reason == NOT_CONFIRMED:
        action.block_reason = None


def _keep_on_today(db: Session, action: Action, reason: str) -> bool:
    """A Today card whose send was blocked or failed stays on Today with the error, so staff can fix it and try
    again. A second channel of a patient who was already reached keeps the old behaviour."""
    if action.kind != "outreach":
        return False
    now = datetime.now(timezone.utc)
    reached = db.scalar(select(func.count()).select_from(Action).where(
        Action.patient_id == action.patient_id, Action.kind == "outreach", Action.id != action.id,
        Action.status.in_(("approved", "sent")), Action.approved_at >= now - timedelta(days=1)))
    if reached:
        return False
    action.status, action.block_reason, action.attempted_at, action.completed_at = "awaiting_approval", reason[:64], now, None
    return True


def mark_blocked(db: Session, action: Action, reason: str) -> None:
    if not _keep_on_today(db, action, reason):
        action.status, action.block_reason, action.completed_at = "blocked", reason, datetime.now(timezone.utc)
    audit.record(db, action.tenant_id, "blocked", f"not sent ({reason.replace('_', ' ')})",
                 status="escalated", patient_id=action.patient_id, action_id=action.id, meta={"reason": reason})


def mark_failed(db: Session, action: Action, reason: str) -> None:
    if not _keep_on_today(db, action, reason):
        action.status, action.block_reason, action.completed_at = "failed", reason[:64], datetime.now(timezone.utc)
    audit.record(db, action.tenant_id, "send_failed", "send failed", status="escalated",
                 patient_id=action.patient_id, action_id=action.id)


def fail_campaign_send(db: Session, action_id: uuid.UUID | None, reason: str) -> None:
    """The provider accepted a campaign message and says later that it did not arrive. It counts as failed, not as sent,
    so the patient has not received it. Nothing sends it again by itself. One the patient answered stays as it is."""
    action = db.get(Action, action_id) if action_id else None
    if action is not None and action.campaign_id and action.status == "sent":
        action.status, action.block_reason, action.completed_at = "failed", reason[:64], datetime.now(timezone.utc)


def mark_replied(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> None:
    """A patient answered. Move the latest sent action to done."""
    a = db.scalar(select(Action).where(Action.tenant_id == tenant_id, Action.patient_id == patient_id,
                                       Action.status == "sent").order_by(Action.sent_at.desc()).limit(1))
    if a:
        a.status, a.replied_at, a.completed_at = "done", datetime.now(timezone.utc), datetime.now(timezone.utc)


def count_in_outreach(db: Session, tenant_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(Action).where(
        Action.tenant_id == tenant_id, Action.status.in_(OPEN_STATUSES))) or 0


def patients_in_outreach(db: Session, tenant_id: uuid.UUID) -> set[uuid.UUID]:
    return set(db.scalars(select(Action.patient_id).where(
        Action.tenant_id == tenant_id, Action.status.in_(OPEN_STATUSES))))


# ---------- the Today list ----------

def today_state(db: Session, tenant_id: uuid.UUID) -> TodayState:
    """The fill state of the clinic's Today list. Locked, so two runs cannot fill the same places twice."""
    st = db.scalar(select(TodayState).where(TodayState.tenant_id == tenant_id).with_for_update())
    if st is None:
        st = TodayState(tenant_id=tenant_id, day=None, filled=0)
        try:
            with db.begin_nested():
                db.add(st)
                db.flush()
        except IntegrityError:
            st = db.scalar(select(TodayState).where(TodayState.tenant_id == tenant_id).with_for_update())
    return st


def withdraw_untouched_legacy(db: Session, tenant_id: uuid.UUID) -> int:
    """Cards from the old rules (recall, reactivation, package) that nobody acted on. Sent and completed ones stay."""
    rows = db.scalars(select(Action).where(
        Action.tenant_id == tenant_id, Action.source == "rules", Action.kind.in_(("recall", "reactivation", "package_expiry")),
        Action.status.in_(("pending_ai", "awaiting_approval")), Action.edited.is_(False)).with_for_update()).all()
    for a in rows:
        a.status, a.completed_at = "withdrawn", datetime.now(timezone.utc)
    return len(rows)


def open_today_cards(db: Session, tenant_id: uuid.UUID) -> list[Action]:
    """Cards on the Today list that nobody has acted on."""
    return list(db.scalars(select(Action).where(
        Action.tenant_id == tenant_id, Action.kind == "outreach", Action.status.in_(("pending_ai", "awaiting_approval")))
        .with_for_update()))


def withdraw(db: Session, a: Action) -> None:
    a.status, a.completed_at = "withdrawn", datetime.now(timezone.utc)


def withdraw_open(db: Session, tenant_id: uuid.UUID, patient_id: uuid.UUID) -> int:
    """This patient must not be contacted: take back every card we started, sent ones aside."""
    rows = db.scalars(select(Action).where(
        Action.tenant_id == tenant_id, Action.patient_id == patient_id, Action.source.in_((*TEMPLATE_SOURCES, "campaign")),
        Action.status.in_(("pending_ai", "awaiting_approval", "approved"))).with_for_update()).all()
    for a in rows:
        withdraw(db, a)
    return len(rows)


def contacted_since(db: Session, tenant_id: uuid.UUID, since: datetime) -> set[uuid.UUID]:
    """Patients we reached out to since `since`: a text or email approved, or a call where we spoke or left a voicemail."""
    when = func.coalesce(Action.sent_at, Action.approved_at, Action.completed_at)
    return set(db.scalars(select(Action.patient_id).where(
        Action.tenant_id == tenant_id, Action.kind.in_(OUTREACH_KINDS), Action.status.in_(("approved", "sent", "done")),
        when >= since)))


def skipped_patients(db: Session, tenant_id: uuid.UUID) -> set[uuid.UUID]:
    return set(db.scalars(select(Action.patient_id).where(
        Action.tenant_id == tenant_id, Action.kind.in_(OUTREACH_KINDS), Action.status == "skipped",
        Action.skip_reason.is_not(None), Action.restored_at.is_(None))))


BOOKING_WINDOW_DAYS = 30  # a booking this soon after we contacted the patient moves them to Booked


def contacted_unbooked(db: Session, tenant_id: uuid.UUID, now: datetime) -> list[Action]:
    return list(db.scalars(select(Action).where(
        Action.tenant_id == tenant_id, Action.kind.in_(OUTREACH_KINDS), Action.status.in_(("sent", "done")),
        Action.booked_at.is_(None), Action.sent_at >= now - timedelta(days=BOOKING_WINDOW_DAYS))))


def close_stale_sent(db: Session, tenant_id: uuid.UUID, before: datetime) -> None:
    """A message sent long ago with no booking and no reply stops being an open card, so the patient can get a new one."""
    now = datetime.now(timezone.utc)
    for a in db.scalars(select(Action).where(
            Action.tenant_id == tenant_id, Action.kind.in_(OUTREACH_KINDS), Action.status == "sent",
            Action.sent_at < before).with_for_update()):
        a.status, a.completed_at = "done", now


def patients_waiting_for_staff(db: Session, tenant_id: uuid.UUID) -> set[uuid.UUID]:
    """Patients who already have a card staff still have to deal with (a reply, a manual card ...)."""
    return set(db.scalars(select(Action.patient_id).where(
        Action.tenant_id == tenant_id, Action.status.in_(("pending_ai", "awaiting_approval")))))


def positive_kinds_waiting(db: Session, tenant_id: uuid.UUID) -> set[str]:
    return set(db.scalars(select(Action.kind).where(
        Action.tenant_id == tenant_id, Action.kind.in_(POSITIVE_KINDS), Action.source == "rules",
        Action.status.in_(("pending_ai", "awaiting_approval")))))


# ---------- bulk email campaigns ----------

def create_campaign_email(db: Session, patient: Patient, campaign_id: uuid.UUID, user_email: str, *, subject: str,
                          text: str, drafts: dict, run_at: datetime, channel: str = "email",
                          template_id: uuid.UUID | None = None) -> Action | None:
    """One approved card for one patient on one channel (email, text or WhatsApp), with its outbox row. The normal send path
    does the rest (consent check, weekly limit, quiet hours, demo mode, one send per card). None when the patient
    already has an open campaign message on that channel: nobody gets the same message twice."""
    now = datetime.now(timezone.utc)
    a = Action(tenant_id=patient.tenant_id, patient_id=patient.id, kind="bulk_email", source="campaign",
               badge_type="watch", badge_label="Watch", channel=channel, status="approved", priority=0,
               context=(f"Campaign email: {subject}" if channel == "email" else
                        f"Campaign {'WhatsApp' if channel == 'whatsapp' else 'text'}: {text}")[:200],
               action_text=KIND_LABELS["bulk_email"], draft_subject=subject if channel == "email" else None,
               draft_body=text, drafts={channel: drafts}, channels=[channel], approved_by=user_email, approved_at=now,
               campaign_id=campaign_id, template_id=template_id, template_level=drafts.get("level") if template_id else None)
    try:
        with db.begin_nested():
            db.add(a)
            db.flush()
            db.add(Outbox(tenant_id=a.tenant_id, action_id=a.id, kind="send", run_at=run_at))
            db.flush()
    except IntegrityError:
        return None
    return a


def withdraw_today_cards(db: Session, tenant_id: uuid.UUID, patient_ids: list[uuid.UUID]) -> int:
    """These patients are being contacted by a campaign: take them off the Today list."""
    if not patient_ids:
        return 0
    rows = db.scalars(select(Action).where(
        Action.tenant_id == tenant_id, Action.patient_id.in_(patient_ids), Action.kind == "outreach",
        Action.status.in_(("pending_ai", "awaiting_approval"))).with_for_update()).all()
    for a in rows:
        withdraw(db, a)
    return len(rows)


def campaign_counts(db: Session, tenant_id: uuid.UUID, campaign_id: uuid.UUID) -> dict:
    """How a campaign is going: waiting (queued or held for quiet hours), sent, failed, blocked (with the reasons)."""
    rows = db.execute(select(Action.status, Action.block_reason, func.count()).where(
        Action.tenant_id == tenant_id, Action.campaign_id == campaign_id).group_by(Action.status, Action.block_reason)).all()
    out = {"waiting": 0, "sent": 0, "failed": 0, "blocked": 0, "blocked_reasons": {}, "failed_reasons": {}}
    for status, reason, n in rows:
        if status in ("approved", "pending_ai", "awaiting_approval"):
            out["waiting"] += n
        elif status in ("sent", "done"):
            out["sent"] += n
        elif status == "failed":
            out["failed"] += n
            out["failed_reasons"][reason or "unknown"] = out["failed_reasons"].get(reason or "unknown", 0) + n
        else:
            out["blocked"] += n
            out["blocked_reasons"][reason or "unknown"] = out["blocked_reasons"].get(reason or "unknown", 0) + n
    out["total"] = out["waiting"] + out["sent"] + out["failed"] + out["blocked"]
    nxt = db.scalar(select(func.min(Outbox.run_at)).join(Action, Action.id == Outbox.action_id).where(
        Action.tenant_id == tenant_id, Action.campaign_id == campaign_id, Action.status == "approved",
        Outbox.run_at > datetime.now(timezone.utc)))
    out["next_send_at"] = nxt.isoformat() if nxt else None
    return out
