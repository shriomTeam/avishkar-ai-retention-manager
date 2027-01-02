"""A campaign to dormant patients, by email, text message or WhatsApp: who can receive it, what it says, and queueing the sends.

This is wiring over the existing machinery. Each recipient gets one approved email card plus an outbox row, so the
normal send path does the consent check, the weekly limit, quiet hours, demo mode and the one-send-per-card guard.
WhatsApp takes no written words: the sender picks one win-back message Meta approved, and only its id is sent to us.
Everything the screen shows is decided here, on the server, and decided again when the campaign is queued.
"""

import uuid
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.message_rules import OPT_OUT_LINES, MedicineNamed, medicine_named
from app.modules import actions, audit, outreach, patients, templates, whatsapp_send
from app.modules.campaigns import templating
from app.modules.campaigns.models import Campaign
from app.modules.outreach import email_config
from app.modules.patients import Patient
from app.modules.tenancy import Tenant, demo_mode, quiet_hours_off, sending_paused, tenant_lang

REASONS = ("unsubscribed", "no_consent", "no_email", "no_phone", "skipped", "future_booking", "contacted_recently",
           "us_number", "offers_stopped", "other_group", "missing_details", "already_received", "shared_number")
CHANNELS = ("email", "sms", "whatsapp")  # the order they are sent in
WHATSAPP_DAILY_LIMIT = 250  # how many people Meta lets a new account write to in 24 hours
WHAT = {"email": "email", "sms": "text message", "whatsapp": "WhatsApp"}
NOT_CONNECTED = "WhatsApp is not connected. Check the Connections page."
PICK_MESSAGE = "Choose an approved WhatsApp message"
FOOTER = {
    "en": "To stop getting these emails, unsubscribe here",
    "fr": "Pour ne plus recevoir ces e-mails, désabonnez-vous ici",
}


class CampaignError(Exception):
    """Something the sender must fix. `status` is the HTTP code the API answers with."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


class Selection(BaseModel):
    all: bool = False  # every dormant patient that matches `search`
    search: str | None = Field(default=None, max_length=100)
    ids: list[uuid.UUID] = Field(default_factory=list, max_length=20000)
    deselected: list[uuid.UUID] = Field(default_factory=list, max_length=20000)


class Template(BaseModel):
    subject: str = Field(default="", max_length=500)
    body: str = Field(default="", max_length=250_000)
    is_html: bool = False
    sms_body: str = Field(default="", max_length=2000)  # the text-message version, used when texts are chosen
    whatsapp_template_id: uuid.UUID | None = None  # an approved message, never words of the sender's own


def pick_channels(channels) -> tuple[str, ...]:
    """The chosen channels, in sending order. At least one; an unknown name is an error."""
    chosen = {str(c) for c in (["email"] if channels is None else channels)}
    bad = chosen - set(CHANNELS)
    if bad or not chosen:
        raise CampaignError("Choose email, text message or WhatsApp")
    return tuple(c for c in CHANNELS if c in chosen)


# ---------- WhatsApp ----------

def whatsapp_connected(db: Session, tenant: Tenant) -> bool:
    return bool(tenant.whatsapp_from_number) and not whatsapp_send.needs_reconnect(db, tenant) and not whatsapp_send.not_routed(db, tenant)


def _wa_message(db: Session, tenant: Tenant, channels, template_id: uuid.UUID | None):
    """The chosen message, or None when none is chosen or it may no longer be used. Refuses WhatsApp without a connection."""
    if "whatsapp" not in channels:
        return None
    if not whatsapp_connected(db, tenant):
        raise CampaignError(NOT_CONNECTED, 409)
    return next((t for t in templates.campaign_choices(db, tenant) if t.id == template_id), None)


def _whatsapp_options(db: Session, tenant: Tenant) -> dict:
    connected = whatsapp_connected(db, tenant)
    return {"connected": connected, "messages": [{"id": str(t.id), "body": t.wa_body or t.body} for t in
                                                  (templates.campaign_choices(db, tenant) if connected else [])]}


# ---------- who ----------

def resolve(db: Session, tenant: Tenant, sel: Selection) -> list[Patient]:
    """The patients picked on the screen. Only dormant patients can ever be picked, whatever ids are sent."""
    if sel.all:
        rows, _ = patients.query_segment(db, tenant.id, "dormant", search=sel.search)
    elif sel.ids:
        rows, _ = patients.query_segment(db, tenant.id, "dormant", ids=sel.ids)
    else:
        rows = []
    gone = set(sel.deselected)
    return [p for p in rows if p.id not in gone]


def classify(db: Session, tenant: Tenant, rows: list[Patient], now: datetime, channel: str = "email",
             fit: dict | None = None) -> dict[uuid.UUID, str | None]:
    """Why each patient cannot get this message on this channel, or None when they can. First matching reason wins.
    `fit`: for WhatsApp, what the chosen message allows (templates.campaign_fit)."""
    ids = [p.id for p in rows]
    skipped = actions.skipped_patients(db, tenant.id)
    recent = actions.contacted_since(db, tenant.id, now - timedelta(days=actions.RETRY_AFTER_DAYS))
    recent |= outreach.messaged_recently(db, tenant, ids, now)
    flagged = patients.suppressed_patients(db, tenant.id, now)
    wa_stopped = patients.opted_out_among(db, tenant.id, "whatsapp", [p.phone for p in rows]) if channel == "whatsapp" else set()
    out: dict[uuid.UUID, str | None] = {}
    for p in rows:
        block = None
        if channel == "sms":
            opted_out, consent, bad_address = p.sms_opted_out_at is not None, p.sms_opt_in, not p.phone
        elif channel == "whatsapp":
            block = actions.whatsapp_block(p, tenant)  # the same rule as on a message card and at send time
            opted_out = p.whatsapp_opted_out_at is not None or p.phone in wa_stopped
            consent, bad_address = block != "no_whatsapp_consent", block == "no_phone_number"
        else:
            opted_out, consent, bad_address = p.email_opted_out_at is not None, p.email_opt_in, not outreach.is_valid_email(p.email)
        if p.id in flagged:
            out[p.id] = "do_not_contact"
        elif opted_out:
            out[p.id] = "unsubscribed"
        elif not consent:
            out[p.id] = "no_consent"
        elif bad_address:
            out[p.id] = "no_email" if channel == "email" else "no_phone"
        elif block == "whatsapp_us_number":
            out[p.id] = "us_number"
        elif p.id in skipped:
            out[p.id] = "skipped"
        elif p.next_appt_at is not None and p.next_appt_at > now:
            out[p.id] = "future_booking"
        elif p.id in recent:
            out[p.id] = "contacted_recently"
        else:
            out[p.id] = fit[p.id][0] if fit else None
    if channel == "whatsapp":  # one message to a number, however many patients share it: the first on the list gets it
        taken: set[str] = set()
        for p in rows:
            if out[p.id] is None:
                if p.phone in taken:
                    out[p.id] = "shared_number"
                taken.add(p.phone)
    return out


def classify_all(db: Session, tenant: Tenant, rows: list[Patient], now: datetime, channels: tuple[str, ...],
                 fit: dict | None = None) -> tuple[dict[str, dict], dict[uuid.UUID, str | None]]:
    """Per channel, and overall: a patient is left out only when no chosen channel can reach them (the reason is the
    first channel's). Choosing only email gives exactly the email verdicts."""
    per = {c: classify(db, tenant, rows, now, c, fit) for c in channels}
    overall = {}
    for p in rows:
        reasons = [per[c][p.id] for c in channels]
        overall[p.id] = None if any(r is None for r in reasons) else reasons[0]
    return per, overall


def summary(verdicts: dict) -> dict:
    excluded: dict[str, int] = {}
    for r in verdicts.values():
        if r:
            excluded[r] = excluded.get(r, 0) + 1
    return {"recipients": sum(1 for r in verdicts.values() if r is None), "excluded": excluded}


# ---------- what ----------

def validate(t: Template, channels: tuple[str, ...] = ("email",)) -> Template:
    """Check the template and return it cleaned (HTML is sanitised). Raises CampaignError listing every problem.
    Only the parts of the chosen channels are checked."""
    errors: list[str] = []
    body = t.body
    if "email" in channels:
        body = templating.sanitize_html(t.body) if t.is_html else t.body.replace("\r\n", "\n")
        errors += templating.check(t.subject, body)
        if t.is_html and t.body.strip() and not body:
            errors.append("The message is empty")
    sms = t.sms_body.replace("\r\n", "\n").strip()
    if "sms" in channels:
        errors += [e for e in templating.check_sms(sms) if e not in errors]
    if errors:
        raise CampaignError(". ".join(errors))
    return Template(subject=t.subject.strip(), body=body, is_html=t.is_html, sms_body=sms,
                    whatsapp_template_id=t.whatsapp_template_id)


def render_message(tenant: Tenant, patient: Patient | None, t: Template, token: str) -> dict:
    """The final subject, text, html and headers for one patient. Never contains a raw placeholder."""
    lang = tenant_lang(tenant)
    first = patient.first_name if patient else None
    es = email_config.email_settings(tenant)
    address = es["postal_address"] or tenant.location or ""
    links = outreach.unsubscribe.links(token)
    kw = dict(first_name=first, clinic_name=tenant.name, lang=lang)
    subject = templating.render(t.subject, **kw)
    if t.is_html:
        html_body = templating.render(t.body, as_html=True, **kw)
        text_body = templating.html_to_text(html_body)
    else:
        html_body = None
        text_body = templating.render(t.body, **kw)
    line = FOOTER[lang]
    text = f"{text_body}\n\n--\n{tenant.name}\n{address}\n{line}: {links['page']}".strip()
    html = None
    if html_body is not None:
        import html as h
        html = (f"{html_body}<hr><p style=\"font-size:12px;color:#666\">{h.escape(tenant.name)}<br>{h.escape(address)}<br>"
                f"<a href=\"{h.escape(links['page'], quote=True)}\">{h.escape(line)}</a></p>")
    for part in (subject, text_body, html_body):
        if part is not None and templating.has_raw_placeholder(part):
            raise CampaignError("A placeholder was left unfilled. Nothing was sent.")
    return {"subject": subject, "body": text, "html": html,
            "headers": {"List-Unsubscribe": f"<{links['post']}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"},
            "unsubscribe_url": links["page"]}


def render_sms(tenant: Tenant, patient: Patient | None, t: Template) -> str:
    """The final text for one patient (the "Reply STOP" line is added when it is sent). No raw placeholder."""
    text = templating.render(t.sms_body, first_name=patient.first_name if patient else None,
                             clinic_name=tenant.name, lang=tenant_lang(tenant))
    if templating.has_raw_placeholder(text):
        raise CampaignError("A placeholder was left unfilled. Nothing was sent.")
    return text


# ---------- preview and test ----------

def _pick_sample(rows: list[Patient], verdicts: dict, wanted: uuid.UUID | None) -> Patient | None:
    if wanted:
        for p in rows:
            if p.id == wanted:
                return p
    for p in rows:
        if verdicts.get(p.id) is None:
            return p
    return rows[0] if rows else None


def preview(db: Session, tenant: Tenant, t: Template, sel: Selection, sample_id: uuid.UUID | None = None,
            channels=("email",)) -> dict:
    channels = pick_channels(channels)
    now = datetime.now(timezone.utc)
    rows = resolve(db, tenant, sel)
    wa = _wa_message(db, tenant, channels, t.whatsapp_template_id)
    fit = templates.campaign_fit(db, tenant, wa, rows, now) if wa else None
    per, verdicts = classify_all(db, tenant, rows, now, channels, fit)
    out = {**summary(verdicts), "selected": len(rows), "errors": [], "sample": None, "channels": list(channels),
           "by_channel": {c: summary(per[c]) for c in channels},
           "whatsapp_over_limit": "whatsapp" in channels and summary(per["whatsapp"])["recipients"] > WHATSAPP_DAILY_LIMIT,
           "setup_problem": outreach.email_setup_problem(tenant) if "email" in channels else None,
           "max_recipients": get_settings().bulk_email_max_recipients}
    try:
        clean = validate(t, channels)
    except CampaignError as exc:
        out["errors"] = str(exc).split(". ")
        return out
    if "whatsapp" in channels and wa is None:
        out["errors"] = [PICK_MESSAGE]
        return out
    p = _pick_sample(rows, verdicts, sample_id)
    if p is not None:
        sample = {"patient": {"id": str(p.id), "name": p.full_name, "email": p.email, "phone": p.phone,
                              "excluded": verdicts.get(p.id)}, "subject": None, "text": None, "html": None, "sms": None, "whatsapp": None}
        if "email" in channels:
            m = render_message(tenant, p, clean, outreach.unsubscribe.TEST_TOKEN)
            sample.update(subject=m["subject"], text=m["body"], html=m["html"])
        if "sms" in channels:
            sample["sms"] = render_sms(tenant, p, clean) + outreach.sms_footer(tenant)
        if "whatsapp" in channels:  # the sample patient if WhatsApp can reach them, else the first one it can
            w = _pick_sample(rows, per["whatsapp"], p.id if per["whatsapp"][p.id] is None else None)
            if w is not None and per["whatsapp"][w.id] is None:
                sample["whatsapp"] = {"name": w.full_name, "phone": w.phone,
                                      "text": fit[w.id][1]["body"] + OPT_OUT_LINES[tenant_lang(tenant)]}
        out["sample"] = sample
    return out


def send_test(db: Session, tenant: Tenant, to: str, t: Template, sel: Selection, sample_id: uuid.UUID | None = None) -> dict:
    """The rendered email goes to `to` (the signed-in user), never to a patient. Its unsubscribe link does nothing."""
    clean = validate(t, ("email",))
    rows = resolve(db, tenant, sel)
    p = _pick_sample(rows, classify(db, tenant, rows, datetime.now(timezone.utc)), sample_id)
    m = render_message(tenant, p, clean, outreach.unsubscribe.TEST_TOKEN)
    es = email_config.email_settings(tenant)
    outreach.get_email_provider().send(to, "[TEST] " + m["subject"], m["body"], es["from_name"], es["from_email"],
                                       html=m["html"], own_unsubscribe=True)
    return {"sent_to": to, "patient": p.full_name if p else None}


# ---------- send ----------

def _schedule(tenant: Tenant, n: int, now: datetime) -> list[datetime]:
    """When each message may go: batches of N, one batch every M seconds, and never inside quiet hours (it waits)."""
    s = get_settings()
    size, gap = max(s.bulk_email_batch_size, 1), timedelta(seconds=max(s.bulk_email_batch_seconds, 0))
    hold_quiet = not quiet_hours_off(tenant) and not demo_mode(tenant)["enabled"]
    t, times = now, []
    for i in range(n):
        if i and i % size == 0:
            t += gap
        if hold_quiet:
            t = outreach.quiet_hours_delay(tenant, t, marketing_text=False)  # bulk email: night hours only
        times.append(t)
    return times


def create(db: Session, tenant: Tenant, user_email: str, request_id: uuid.UUID, t: Template, sel: Selection,
           expected: int | None = None, channels=("email",), confirm_medicine: bool = False) -> tuple[Campaign, bool]:
    """Queue the campaign. Returns (campaign, created). The same request id again returns the first campaign and
    sends nothing new, so a double click or a retry cannot send an email twice."""
    existing = db.scalar(select(Campaign).where(Campaign.tenant_id == tenant.id, Campaign.request_id == request_id))
    if existing is not None:
        return existing, False
    if sending_paused(tenant):
        raise CampaignError(actions.PAUSED, 409)
    channels = pick_channels(channels)
    clean = validate(t, channels)
    written = [clean.subject, clean.body] if "email" in channels else []
    medicine = medicine_named("\n".join(written + ([clean.sms_body] if "sms" in channels else [])), ignore=tenant.name)
    if medicine and not confirm_medicine:
        raise MedicineNamed(medicine)
    problem = outreach.email_setup_problem(tenant) if "email" in channels else None
    if problem:
        raise CampaignError(problem, 409)

    now = datetime.now(timezone.utc)
    actions.close_stale_sent(db, tenant.id, now - timedelta(days=actions.RETRY_AFTER_DAYS))
    wa = _wa_message(db, tenant, channels, clean.whatsapp_template_id)
    if "whatsapp" in channels and wa is None:
        raise CampaignError(PICK_MESSAGE, 409)
    rows = resolve(db, tenant, sel)
    fit = templates.campaign_fit(db, tenant, wa, rows, now) if wa else None
    per, verdicts = classify_all(db, tenant, rows, now, channels, fit)  # decided again: the list may have changed since the screen
    chosen = [p for p in rows if verdicts[p.id] is None]
    if not chosen:
        raise CampaignError("Nobody on this list can receive the email" if channels == ("email",)
                            else "Nobody on this list can receive the message", 422)
    if len(chosen) > get_settings().bulk_email_max_recipients:
        raise CampaignError(f"At most {get_settings().bulk_email_max_recipients} patients per campaign. Select fewer.", 422)
    if expected is not None and expected != len(chosen):
        raise CampaignError("The list changed since you looked at it. Check the numbers and confirm again.", 409)
    for p in chosen:  # render everything first: one bad template or name stops the whole send before anything is queued
        if "email" in channels:
            render_message(tenant, p, clean, outreach.unsubscribe.TEST_TOKEN)
        if "sms" in channels:
            render_sms(tenant, p, clean)

    campaign = Campaign(tenant_id=tenant.id, request_id=request_id, created_by=user_email, subject=clean.subject,
                        body=clean.body, is_html=clean.is_html, recipients=0, excluded=summary(verdicts)["excluded"],
                        sms_body=clean.sms_body if "sms" in channels else None, channels=",".join(channels),
                        whatsapp_template_id=wa.id if wa else None)
    try:
        with db.begin_nested():
            db.add(campaign)
            db.flush()
    except IntegrityError:  # a second click got here at the same time: the first one wins
        return db.scalar(select(Campaign).where(Campaign.tenant_id == tenant.id, Campaign.request_id == request_id)), False

    jobs = [(p, c) for p in chosen for c in channels if per[c][p.id] is None]  # one message per patient per channel
    times = _schedule(tenant, len(jobs), now)
    queued: list[uuid.UUID] = []
    for (p, channel), when in zip(jobs, times, strict=True):
        if channel == "whatsapp":
            draft = fit[p.id][1]
            a = actions.create_campaign_email(db, p, campaign.id, user_email, subject="", text=draft["body"],
                                              drafts=draft, run_at=when, channel="whatsapp", template_id=wa.id)
        elif channel == "sms":
            text = render_sms(tenant, p, clean)
            a = actions.create_campaign_email(db, p, campaign.id, user_email, subject="", text=text,
                                              drafts={"body": text}, run_at=when, channel="sms")
        else:
            m = render_message(tenant, p, clean, outreach.unsubscribe.make_token(tenant.id, p.id))
            a = actions.create_campaign_email(db, p, campaign.id, user_email, subject=m["subject"], text=m["body"],
                                              drafts={"subject": m["subject"], "body": m["body"], "html": m["html"],
                                                      "headers": m["headers"], "unsubscribe_url": m["unsubscribe_url"]},
                                              run_at=when)
        if a is not None and p.id not in queued:
            queued.append(p.id)
    campaign.recipients = len(queued)
    actions.withdraw_today_cards(db, tenant.id, queued)
    if medicine:
        audit.record(db, tenant.id, "medicine_confirmed", f"Campaign sent with a medicine name ({medicine})",
                     actor_type="user", actor_id=user_email, meta={"campaign_id": str(campaign.id)})
    audit.record(db, tenant.id, "campaign_created",
                 f"Campaign ({' and '.join(WHAT[c] for c in channels)}) queued for {len(queued)} dormant patients: "
                 f"{clean.subject or clean.sms_body or (wa.wa_body or wa.body)}"[:200],
                 status="queued", actor_type="user", actor_id=user_email,
                 meta={"campaign_id": str(campaign.id), "recipients": len(queued), "excluded": campaign.excluded})
    db.flush()
    return campaign, True


def status(db: Session, tenant: Tenant, campaign_id: uuid.UUID) -> dict:
    c = db.get(Campaign, campaign_id)
    if c is None or c.tenant_id != tenant.id:
        raise LookupError("campaign not found")
    counts = actions.campaign_counts(db, tenant.id, c.id)
    return {"id": str(c.id), "subject": c.subject, "recipients": c.recipients, "excluded": c.excluded,
            "channels": c.channels.split(","),
            "created_at": c.created_at.isoformat(), **counts, "finished": counts["waiting"] == 0}


def dormant_page(db: Session, tenant: Tenant, search: str | None, offset: int, limit: int,
                 channels=("email",), whatsapp_template_id: uuid.UUID | None = None) -> dict:
    """The full dormant list for the picker (every dormant patient, including over a year), with each one's status."""
    now = datetime.now(timezone.utc)
    page, total = patients.query_segment(db, tenant.id, "dormant", search=search, offset=offset, limit=limit)
    everyone, _ = patients.query_segment(db, tenant.id, "dormant", search=search)
    channels = pick_channels(channels)
    wa = _wa_message(db, tenant, channels, whatsapp_template_id)
    fit = templates.campaign_fit(db, tenant, wa, everyone, now) if wa else None
    per, verdicts = classify_all(db, tenant, everyone, now, channels, fit)
    overall = summary(verdicts)
    return {
        "total": total, "eligible": overall["recipients"], "excluded": overall["excluded"],
        "whatsapp": _whatsapp_options(db, tenant),
        "rows": [{"id": str(p.id), "name": p.full_name, "email": p.email or "",
                  "last_visit": p.last_visit_at.date().isoformat() if p.last_visit_at else None,
                  "days": (now - p.last_visit_at).days if p.last_visit_at else None,
                  "phone": p.phone or "", "can": [c for c in channels if per[c][p.id] is None],
                  "spend": float(p.ltv), "excluded": verdicts[p.id]} for p in page],
    }
