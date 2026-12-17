"""Bulk email to dormant patients: who can receive it, what it says, and queueing the sends.

This is wiring over the existing machinery. Each recipient gets one approved email card plus an outbox row, so the
normal send path does the consent check, the weekly limit, quiet hours, demo mode and the one-send-per-card guard.
Everything the screen shows is decided here, on the server, and decided again when the campaign is queued.
"""

import uuid
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules import actions, audit, outreach, patients
from app.modules.campaigns import templating
from app.modules.campaigns.models import Campaign
from app.modules.outreach import email_config
from app.modules.patients import Patient
from app.modules.tenancy import Tenant, demo_mode, quiet_hours_off, tenant_lang

REASONS = ("unsubscribed", "no_consent", "no_email", "skipped", "future_booking", "contacted_recently")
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


def classify(db: Session, tenant: Tenant, rows: list[Patient], now: datetime) -> dict[uuid.UUID, str | None]:
    """Why each patient cannot get this email, or None when they can. First matching reason wins."""
    ids = [p.id for p in rows]
    skipped = actions.skipped_patients(db, tenant.id)
    recent = actions.contacted_since(db, tenant.id, now - timedelta(days=actions.RETRY_AFTER_DAYS))
    recent |= outreach.messaged_recently(db, tenant, ids, now)
    out: dict[uuid.UUID, str | None] = {}
    for p in rows:
        if p.email_opted_out_at is not None:
            out[p.id] = "unsubscribed"
        elif not p.email_opt_in:
            out[p.id] = "no_consent"
        elif not outreach.is_valid_email(p.email):
            out[p.id] = "no_email"
        elif p.id in skipped:
            out[p.id] = "skipped"
        elif p.next_appt_at is not None and p.next_appt_at > now:
            out[p.id] = "future_booking"
        elif p.id in recent:
            out[p.id] = "contacted_recently"
        else:
            out[p.id] = None
    return out


def summary(verdicts: dict) -> dict:
    excluded: dict[str, int] = {}
    for r in verdicts.values():
        if r:
            excluded[r] = excluded.get(r, 0) + 1
    return {"recipients": sum(1 for r in verdicts.values() if r is None), "excluded": excluded}


# ---------- what ----------

def validate(t: Template) -> Template:
    """Check the template and return it cleaned (HTML is sanitised). Raises CampaignError listing every problem."""
    body = templating.sanitize_html(t.body) if t.is_html else t.body.replace("\r\n", "\n")
    errors = templating.check(t.subject, body)
    if t.is_html and t.body.strip() and not body:
        errors.append("The message is empty")
    if errors:
        raise CampaignError(". ".join(errors))
    return Template(subject=t.subject.strip(), body=body, is_html=t.is_html)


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


def preview(db: Session, tenant: Tenant, t: Template, sel: Selection, sample_id: uuid.UUID | None = None) -> dict:
    now = datetime.now(timezone.utc)
    rows = resolve(db, tenant, sel)
    verdicts = classify(db, tenant, rows, now)
    out = {**summary(verdicts), "selected": len(rows), "errors": [], "sample": None,
           "setup_problem": outreach.email_setup_problem(tenant), "max_recipients": get_settings().bulk_email_max_recipients}
    try:
        clean = validate(t)
    except CampaignError as exc:
        out["errors"] = str(exc).split(". ")
        return out
    p = _pick_sample(rows, verdicts, sample_id)
    if p is not None:
        m = render_message(tenant, p, clean, outreach.unsubscribe.TEST_TOKEN)
        out["sample"] = {"patient": {"id": str(p.id), "name": p.full_name, "email": p.email, "excluded": verdicts.get(p.id)},
                         "subject": m["subject"], "text": m["body"], "html": m["html"]}
    return out


def send_test(db: Session, tenant: Tenant, to: str, t: Template, sel: Selection, sample_id: uuid.UUID | None = None) -> dict:
    """The rendered email goes to `to` (the signed-in user), never to a patient. Its unsubscribe link does nothing."""
    clean = validate(t)
    rows = resolve(db, tenant, sel)
    p = _pick_sample(rows, classify(db, tenant, rows, datetime.now(timezone.utc)), sample_id)
    m = render_message(tenant, p, clean, outreach.unsubscribe.TEST_TOKEN)
    es = email_config.email_settings(tenant)
    outreach.get_email_provider().send(to, "[TEST] " + m["subject"], m["body"], es["from_name"], es["from_email"],
                                       html=m["html"], own_unsubscribe=True)
    return {"sent_to": to, "patient": p.full_name if p else None}


# ---------- send ----------

def _schedule(tenant: Tenant, n: int, now: datetime) -> list[datetime]:
    """When each email may go: batches of N, one batch every M seconds, and never inside quiet hours (it waits)."""
    s = get_settings()
    size, gap = max(s.bulk_email_batch_size, 1), timedelta(seconds=max(s.bulk_email_batch_seconds, 0))
    hold_quiet = not quiet_hours_off(tenant) and not demo_mode(tenant)["enabled"]
    t, times = now, []
    for i in range(n):
        if i and i % size == 0:
            t += gap
        if hold_quiet:
            t = outreach.quiet_hours_delay(tenant, t)
        times.append(t)
    return times


def create(db: Session, tenant: Tenant, user_email: str, request_id: uuid.UUID, t: Template, sel: Selection,
           expected: int | None = None) -> tuple[Campaign, bool]:
    """Queue the campaign. Returns (campaign, created). The same request id again returns the first campaign and
    sends nothing new, so a double click or a retry cannot send an email twice."""
    existing = db.scalar(select(Campaign).where(Campaign.tenant_id == tenant.id, Campaign.request_id == request_id))
    if existing is not None:
        return existing, False
    clean = validate(t)
    problem = outreach.email_setup_problem(tenant)
    if problem:
        raise CampaignError(problem, 409)

    now = datetime.now(timezone.utc)
    actions.close_stale_sent(db, tenant.id, now - timedelta(days=actions.RETRY_AFTER_DAYS))
    rows = resolve(db, tenant, sel)
    verdicts = classify(db, tenant, rows, now)  # decided again here: the list may have changed since the screen
    chosen = [p for p in rows if verdicts[p.id] is None]
    if not chosen:
        raise CampaignError("Nobody on this list can receive the email", 422)
    if len(chosen) > get_settings().bulk_email_max_recipients:
        raise CampaignError(f"At most {get_settings().bulk_email_max_recipients} patients per campaign. Select fewer.", 422)
    if expected is not None and expected != len(chosen):
        raise CampaignError("The list changed since you looked at it. Check the numbers and confirm again.", 409)
    for p in chosen:  # render everything first: one bad template or name stops the whole send before anything is queued
        render_message(tenant, p, clean, outreach.unsubscribe.TEST_TOKEN)

    campaign = Campaign(tenant_id=tenant.id, request_id=request_id, created_by=user_email, subject=clean.subject,
                        body=clean.body, is_html=clean.is_html, recipients=0, excluded=summary(verdicts)["excluded"])
    try:
        with db.begin_nested():
            db.add(campaign)
            db.flush()
    except IntegrityError:  # a second click got here at the same time: the first one wins
        return db.scalar(select(Campaign).where(Campaign.tenant_id == tenant.id, Campaign.request_id == request_id)), False

    times = _schedule(tenant, len(chosen), now)
    queued = []
    for p, when in zip(chosen, times, strict=True):
        m = render_message(tenant, p, clean, outreach.unsubscribe.make_token(tenant.id, p.id))
        a = actions.create_campaign_email(db, p, campaign.id, user_email, subject=m["subject"], text=m["body"],
                                          drafts={"subject": m["subject"], "body": m["body"], "html": m["html"],
                                                  "headers": m["headers"], "unsubscribe_url": m["unsubscribe_url"]},
                                          run_at=when)
        if a is not None:
            queued.append(p.id)
    campaign.recipients = len(queued)
    actions.withdraw_today_cards(db, tenant.id, queued)
    audit.record(db, tenant.id, "campaign_created", f"Bulk email queued for {len(queued)} dormant patients: {clean.subject}"[:200],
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
            "created_at": c.created_at.isoformat(), **counts, "finished": counts["waiting"] == 0}


def dormant_page(db: Session, tenant: Tenant, search: str | None, offset: int, limit: int) -> dict:
    """The full dormant list for the picker (every dormant patient, including over a year), with each one's status."""
    now = datetime.now(timezone.utc)
    page, total = patients.query_segment(db, tenant.id, "dormant", search=search, offset=offset, limit=limit)
    everyone, _ = patients.query_segment(db, tenant.id, "dormant", search=search)
    overall = summary(classify(db, tenant, everyone, now))
    verdicts = classify(db, tenant, page, now)
    return {
        "total": total, "eligible": overall["recipients"], "excluded": overall["excluded"],
        "rows": [{"id": str(p.id), "name": p.full_name, "email": p.email or "",
                  "last_visit": p.last_visit_at.date().isoformat() if p.last_visit_at else None,
                  "days": (now - p.last_visit_at).days if p.last_visit_at else None,
                  "spend": float(p.ltv), "excluded": verdicts[p.id]} for p in page],
    }
