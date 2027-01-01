"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ago, post } from "@/lib/api";
import { locale, T, useT } from "@/lib/i18n";
import { WHY } from "@/components/edit-why";
import { useToast } from "@/components/toast";
import { Modal } from "@/components/ui";

/* Shared by the admin pages for one clinic's messages (/admin/clinics/…/templates) and "How this message was made" on the
   clinic's cards. */

export type Channel = "sms" | "email" | "whatsapp" | "call"; // call: a script the clinic's staff read out
export type Language = "fr" | "en";
export type Message = {
  id: string; version: number; purpose: string; channel: Channel; language: Language; segment_key: string; required_slots: string[];
  subject: string | null; body: string; status: "in_review" | "approved" | "rejected" | "retired"; source: string; created_by: string; created_at: string;
  reviewed_by: string | null; approved_by: string | null; reject_reason: string | null; sent: number; criteria_id?: string | null;
  feedback?: { used?: number; edited?: number; swapped?: number };
  wa_status?: "pending" | "approved" | "rejected" | "paused" | "disabled" | "error" | null; wa_reason?: string | null; wa_category?: "marketing" | "utility" | null; // WhatsApp's own answer
};
/** A message the clinic's people changed before approving it: `template` is ours, `body` is theirs. No body: it was personal or not shared. */
export type Change = { id: string; template: Message; criteria_id: string | null; reason: string | null; subject: string | null; body: string | null; at: string };
export type Values = Record<string, string>;
export type Choices = {
  purpose: string; treatment: string | null; category: string | null; lapse_window: string | null; visit_tier: string | null; injector: boolean;
  service: string | null; group: string | null; staff: string | null; gender: string | null; spend: number | null; missed: boolean; when: string | null;
};
export type Names = Record<string, string>; // id -> the clinic's own name for a service, a service category or a person
type Tr = ReturnType<typeof useT>["t"];

/** Where the messages of the clinic in the address live: the same path for the pages and for the API. */
export function useBase() {
  const { clinic } = useParams<{ clinic: string }>();
  return `/admin/clinics/${clinic}/templates`;
}

export const PURPOSES = [
  { key: "reactivation", label: T("Win-back"), hint: T("They have not come for a while") },
  { key: "reminder", label: T("Treatment due"), hint: T("Their next session is coming up") },
  { key: "followup", label: T("Follow-up, not booked yet"), hint: T("Their next session is due and nothing is booked") },
  { key: "thanks", label: T("Thank-you after a visit"), hint: T("They came a few days ago") },
  { key: "review", label: T("Review request"), hint: T("Ask for an honest review") },
  { key: "package", label: T("Package ending"), hint: T("Sessions left that will expire") },
];
export const TREATMENT: Record<string, string> = {
  antiwrinkle: T("Anti-wrinkle"), filler: T("Filler"), skin_booster: T("Skin booster"), facial: T("Facial"), peel: T("Peel"), skin_renewal: T("Skin renewal"),
  body_contouring: T("Body contouring"), lymphatic_massage: T("Lymphatic massage"), laser_hair_removal: T("Laser hair removal"), light_therapy: T("Light therapy"),
  scalp_care: T("Scalp care"), haircare: T("Hair care"), lashes: T("Lashes"), brows: T("Brows"), nails: T("Nails"), waxing: T("Waxing"), massage: T("Massage"),
  iv_therapy: T("IV therapy"), consultation: T("Consultation"),
};
export const CATEGORY: Record<string, string> = {
  injectables: T("Any injectable treatment"), skin: T("Any skin treatment"), body: T("Any body treatment"), laser: T("Any laser treatment"), hair: T("Any hair treatment"),
  beauty: T("Any beauty treatment"), wellness: T("Any wellness treatment"), medical: T("Any medical treatment"), other: T("Other treatments"),
};
export const WINDOW: Record<string, string> = {
  "0-3m": T("last visit less than 3 months ago"), "3-6m": T("last visit 3 to 6 months ago"), "6-9m": T("last visit 6 to 9 months ago"),
  "9-12m": T("last visit 9 to 12 months ago"), "12m+": T("last visit over 12 months ago"),
};
export const TIER: Record<string, string> = { t1: T("1 visit so far"), t2: T("2 to 4 visits so far"), t3: T("5 or more visits so far") };
export const GENDER: Record<string, string> = { f: T("Women"), m: T("Men") };
export const TIME: Record<string, string> = { weekday: T("usually comes on weekdays, before 5 pm"), evening: T("usually comes on weekday evenings"), weekend: T("usually comes at the weekend") };
export const DETAIL: Record<string, string> = {
  first_name: T("First name"), clinic_name: T("Clinic"), treatment_name: T("Treatment"), service_name: T("Service name"), time_since_visit: T("Time since the last visit"),
  injector_name: T("Practitioner"), booking_link: T("Booking link"), review_link: T("Review link"),
};
export const CHANNEL: Record<Channel, string> = { sms: T("Text"), email: T("Email"), whatsapp: T("WhatsApp"), call: T("Call script") };
/** We may send it: approved here, and for WhatsApp also there. */
export const inUse = (m: Message) => m.status === "approved" && (m.channel !== "whatsapp" || m.wa_status === "approved");
export const LANG: Record<Language, string> = { en: T("English"), fr: T("French") };

const label = (map: Record<string, string>, key: string) => map[key] ?? key;
export const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const purposeOf = (t: Tr, key: string) => t(PURPOSES.find((p) => p.key === key)?.label ?? key);

/** "c:skin|6-9m|any" back into the choices behind it. */
export function choicesOf(purpose: string, key: string): Choices {
  const all = key === "universal" ? [] : key.split("|");
  const more = Object.fromEntries(all.slice(3).filter((x) => x.includes("=")).map((x) => x.split("=")));
  const p = all.filter((x) => !x.includes("="));
  const at = (i: number) => (p[i] && p[i] !== "any" ? p[i] : null);
  const who = at(0);
  const own = who && /^[sg]:/.test(who) ? who.slice(2) : null;
  const isCategory = !!who && !own && (who.startsWith("c:") || p.length < 3);
  return { purpose, service: who?.startsWith("s:") ? own : null, group: who?.startsWith("g:") ? own : null, treatment: who && !own && !isCategory ? who : null, category: who && isCategory ? who.replace("c:", "") : null,
    lapse_window: at(1), visit_tier: at(2), injector: p[3] === "injector",
    staff: more.staff ?? null, gender: more.gender ?? null, spend: more.spend ? Number(more.spend) : null, missed: more.missed === "yes", when: more.when ?? null };
}

/** The conditions in words: "Facial · last visit 6 to 9 months ago". Empty when it is for any patient. */
export function conditions(t: Tr, key: string, names: Names = {}): string {
  const c = choicesOf("", key);
  const own = (id: string) => names[id] || t("a name that is no longer on file");
  return upper([c.service && own(c.service), c.group && t("All of “{name}”", { name: own(c.group) }), c.treatment && t(label(TREATMENT, c.treatment)), c.category && t(label(CATEGORY, c.category)), c.lapse_window && t(label(WINDOW, c.lapse_window)),
    c.visit_tier && t(label(TIER, c.visit_tier)), c.injector && t("practitioner on file"),
    c.staff && t("seen by {name}", { name: own(c.staff) }), c.gender && t(label(GENDER, c.gender)), c.spend && t("spent {n} or more in total", { n: c.spend.toLocaleString(locale()) }),
    c.missed && t("missed their last appointment"), c.when && t(label(TIME, c.when))].filter(Boolean).join(" · "));
}

/** An answer of the API may hold several reasons: "No subject. Holds a digit". Each one is translated. */
export function useReasons() {
  const { ts, t } = useT();
  const all = (text: string) => text.split(". ").map((x) => ts(x)).join(". ");
  return { reasons: all, failure: (e: unknown) => (e instanceof Error ? all(e.message) : t("Something went wrong")) };
}

export function usePeople() {
  const { tn } = useT();
  return (n: number) => tn(n, "{n} patient", "{n} patients", { n: n.toLocaleString(locale()) });
}

/** The four steps, so the page explains itself. `done` counts the steps finished for these criteria. */
export function Steps({ done = -1 }: { done?: number }) {
  const { t } = useT();
  const steps = [
    [t("Choose criteria"), t("Which patients, and why you write")], [t("Add messages"), t("Write them yourself or draft with AI")],
    [t("Approve"), t("Nothing is used before you approve it")], [t("In use"), t("It appears on the patient's card. The clinic approves or changes it, then sends it")],
  ];
  return (
    <ol className="flow">
      {steps.map(([title, text], i) => (
        <li key={i} className={`flow__step${i < done ? " flow__step--done" : i === done ? " flow__step--now" : ""}`} aria-current={i === done ? "step" : undefined}>
          <span className="flow__num">{i < done ? <i className="ti ti-check" aria-label={t("Done")} /> : i + 1}</span>
          <span><strong>{title}</strong><span className="flow__text">{text}</span></span>
        </li>
      ))}
    </ol>
  );
}

/** Text with its details marked, or filled with a made-up patient. */
export function Filled({ text, values }: { text: string; values?: Values | null }) {
  const { t } = useT();
  return <>{text.split(/(\{[a-z_]+\})/).map((part, i) => {
    const slot = /^\{([a-z_]+)\}$/.exec(part)?.[1];
    if (!slot) return part;
    return values?.[slot] ? <span key={i}>{values[slot]}</span> : <span key={i} className="slot">{DETAIL[slot] ? t(DETAIL[slot]) : part}</span>;
  })}</>;
}

const WA: Record<NonNullable<Message["wa_status"]>, string> = {
  pending: T("Waiting for WhatsApp to approve it"), approved: T("Approved by WhatsApp"), rejected: T("Refused by WhatsApp"), paused: T("Paused by WhatsApp"),
  disabled: T("Switched off by WhatsApp"), error: T("Did not reach WhatsApp"),
};
const WAITS = T("Not sent to WhatsApp yet: the clinic has no WhatsApp number");

export function MessageCard({ m, values, where, missing, noNumber, onChanged }: {
  m: Message; noNumber?: boolean; // the clinic has no WhatsApp number yet
  values?: Values | null; where?: React.ReactNode; missing: string[]; onChanged: () => Promise<unknown>;
}) {
  const { t, tn } = useT();
  const { failure } = useReasons();
  const base = useBase();
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<"edit" | "reject" | "retire" | null>(null);
  const [reason, setReason] = useState("");
  const toast = useToast();
  const run = async (path: string, body: object | undefined, ok: string) => {
    setBusy(true);
    try {
      const r = await post<{ cards_written_again?: number; wa_status?: Message["wa_status"]; wa_waits?: boolean }>(`${base}/${m.id}/${path}`, body);
      const n = r.cards_written_again ?? 0;
      const said = r.wa_status && r.wa_status !== "approved" ? `${ok} ${t(WA[r.wa_status])}` : r.wa_waits ? `${ok} ${t(WAITS)}` : ok;
      toast(n ? `${said} ${tn(n, "{n} waiting card is being filled in.", "{n} waiting cards are being filled in.")}` : said, r.wa_status === "error");
      setOpen(null); await onChanged();
    } catch (e) { toast(failure(e), true); }
    finally { setBusy(false); }
  };
  const live = m.status === "in_review" || m.status === "approved";
  const needs = live ? m.required_slots.filter((s) => missing.includes(s)) : [];
  return (
    <article className={`note tpl tpl--${m.status}`}>
      {where}
      <div className="note__preview">
        {m.subject && <div className="note__subject">{t("Subject:")} <Filled text={m.subject} values={values} /></div>}
        <div className="tpl__body"><Filled text={m.body} values={values} /></div>
      </div>
      <div className="note__context">
        {m.source === "ai" ? t("Drafted by AI") : m.source === "starter" ? t("Starter message") : t("Written by hand")} · {m.created_by} · {ago(m.created_at)}{m.version > 1 && ` · ${t("version {n}", { n: m.version })}`}
      </div>
      {m.reviewed_by && m.status !== "in_review" && <div className="note__context">{m.status === "rejected" ? t("Rejected by {who}", { who: m.reviewed_by })
        : `${m.approved_by === "clinic" ? t("Approved by the clinic ({who})", { who: m.reviewed_by }) : t("Approved by {who}", { who: m.reviewed_by })} · ${m.channel === "call" ? tn(m.sent, "{n} call made with it", "{n} calls made with it") : tn(m.sent, "sent {n} time", "sent {n} times")}`}</div>}
      {m.channel === "whatsapp" && m.status === "approved" && (
        <div className="note__context"><span className={`crit__pill${m.wa_status === "approved" ? " crit__pill--ok" : " crit__pill--wait"}`}>{t(!m.wa_status && noNumber ? WAITS : WA[m.wa_status ?? "error"])}</span>
          {m.wa_category && <> {m.wa_category === "utility" ? t("Category at WhatsApp: utility") : t("Category at WhatsApp: marketing")}</>}
          {m.wa_reason && m.wa_status !== "approved" && <div>{t("Reason: {why}", { why: m.wa_reason })}</div>}
          {m.wa_status === "rejected" && <div>{t("Edit the message and approve the new version. It is sent to WhatsApp again.")}</div>}</div>
      )}
      <Said m={m} />
      {m.reject_reason && <div className="note__context">{t("Reason: {why}", { why: m.reject_reason })}</div>}
      {needs.length > 0 && <div className="note__context"><strong>{t("Not used until the clinic adds this in its Settings: {what}", { what: needs.map((s) => t(DETAIL[s])).join(", ") })}</strong></div>}
      {live && (
        <div className="note__buttons" style={{ marginTop: 12 }}>
          {m.status === "in_review" && <button className="note__btn note__btn--primary" disabled={busy} onClick={() => run("approve", undefined, t("Approved."))}>{busy ? t("Approving…") : t("Approve")}</button>}
          {m.channel === "whatsapp" && m.status === "approved" && (m.wa_status === "pending" || m.wa_status === "paused"
            ? <button className="note__btn note__btn--secondary" disabled={busy} onClick={() => run("whatsapp", undefined, t("Checked."))}>{t("Check now")}</button>
            : (m.wa_status === "error" || (!m.wa_status && !noNumber)) && <button className="note__btn note__btn--primary" disabled={busy} onClick={() => run("whatsapp", undefined, t("Sent to WhatsApp."))}>{t("Send to WhatsApp again")}</button>)}
          <button className="note__btn note__btn--secondary" disabled={busy} onClick={() => setOpen("edit")}>{t("Edit")}</button>
          {m.status === "in_review" ? <button className="note__btn note__btn--secondary" disabled={busy} onClick={() => setOpen("reject")}>{t("Reject")}</button>
            : <button className="note__btn note__btn--secondary" disabled={busy} onClick={() => setOpen("retire")}>{t("Stop using")}</button>}
        </div>
      )}
      {open === "edit" && <WriteModal title={t("Edit message")} channel={m.channel} language={m.language} subject={m.subject ?? ""} body={m.body} values={values} missing={missing}
        note={m.status === "approved" ? t("The approved text stays in use until you approve the new version.") : t("Saved as a new version. You approve it next.")}
        onClose={() => setOpen(null)}
        onSave={async (subject, body) => { await post(`${base}/${m.id}/edit`, { subject, body }); toast(t("Saved. Approve it to use it.")); setOpen(null); await onChanged(); }} />}
      {open === "reject" && (
        <Modal title={t("Reject this message?")} sub={t("It is never used. The reason is kept with it.")} onClose={() => setOpen(null)}>
          <label className="field">{t("Reason")}<textarea className="input" rows={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          <div className="modal__actions">
            <button className="conn__btn" onClick={() => setOpen(null)}>{t("Cancel")}</button>
            <button className="conn__btn conn__btn--primary tpl__primary" disabled={busy || !reason.trim()} onClick={() => run("reject", { reason }, t("Rejected"))}>{t("Reject")}</button>
          </div>
        </Modal>
      )}
      {open === "retire" && (
        <Modal title={t("Stop using this message?")} sub={t("Cards that hold it, and are not sent yet, get another message.")} onClose={() => setOpen(null)}>
          <div className="modal__actions">
            <button className="conn__btn" onClick={() => setOpen(null)}>{t("Cancel")}</button>
            <button className="conn__btn conn__btn--primary tpl__primary" disabled={busy} onClick={() => run("retire", undefined, t("Not used any more."))}>{t("Stop using")}</button>
          </div>
        </Modal>
      )}
    </article>
  );
}

/** What the clinic's people did with this message so far. */
function Said({ m: { feedback: f } }: { m: Message }) {
  const { t, tn } = useT();
  if (!f?.used && !f?.edited && !f?.swapped) return null;
  return (
    <div className="said" aria-label={t("What the clinic did with it")}>
      {!!f.used && <span className="crit__pill crit__pill--ok">{tn(f.used, "{n} approved as written", "{n} approved as written")}</span>}
      {!!f.edited && <span className="crit__pill crit__pill--wait">{tn(f.edited, "{n} changed first", "{n} changed first")}</span>}
      {!!f.swapped && <span className="crit__pill">{tn(f.swapped, "{n} swapped for another", "{n} swapped for another")}</span>}
    </div>
  );
}

/** One message the clinic changed: ours, theirs, and a way to make theirs the next version. */
export function ChangeCard({ c, where, missing, onChanged }: { c: Change; where?: React.ReactNode; missing: string[]; onChanged: () => Promise<unknown> }) {
  const { t } = useT();
  const base = useBase();
  const [open, setOpen] = useState(false);
  const toast = useToast();
  const m = c.template;
  const text = (label: string, subject: string | null, body: string) => (
    <div className="note__preview">
      <p className="change__label">{label}</p>
      {subject && <div className="note__subject">{t("Subject:")} <Filled text={subject} /></div>}
      <div className="tpl__body"><Filled text={body} /></div>
    </div>
  );
  return (
    <article className="note tpl">
      {where}
      {text(t("Our message"), m.subject, m.body)}
      {c.body ? text(t("The clinic's text"), c.subject, c.body) : <div className="note__context">{c.reason === "personal" ? t("The new text was personal for one patient, so it is not kept.") : t("The clinic did not share the new text.")}</div>}
      <div className="note__context">{t("Reason: {why}", { why: c.reason ? t(WHY[c.reason] ?? c.reason) : t("not given") })} · {ago(c.at)}</div>
      {c.body && (m.status === "approved" || m.status === "in_review") && (
        <div className="note__buttons" style={{ marginTop: 12 }}>
          <button className="note__btn note__btn--secondary" onClick={() => setOpen(true)}>{t("Use this wording")}</button>
        </div>
      )}
      {open && c.body && <WriteModal title={t("Use this wording")} channel={m.channel} language={m.language} subject={c.subject ?? ""} body={c.body} missing={missing} ready
        note={t("Check it first. It is saved as a new version, and you approve it next.")} onClose={() => setOpen(false)}
        onSave={async (subject, body) => { await post(`${base}/${m.id}/edit`, { subject, body }); toast(t("Saved. Approve it to use it.")); setOpen(false); await onChanged(); }} />}
    </article>
  );
}

/** Write or edit one message: click a detail to put it in the text, and see how it reads. */
export function WriteModal({ title, note, channel, language, subject: s0 = "", body: b0 = "", values, missing, ready = false, onClose, onSave }: {
  title: string; note: string; channel: Channel; language: Language; subject?: string; body?: string; values?: Values | null; missing: string[];
  ready?: boolean; // the text it opens with may be saved as it is
  onClose: () => void; onSave: (subject: string | null, body: string) => Promise<void>;
}) {
  const { t } = useT();
  const { failure } = useReasons();
  const [subject, setSubject] = useState(s0);
  const [body, setBody] = useState(b0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const caret = useRef<number | null>(null);
  useEffect(() => setError(null), [subject, body]); // the reason was about the earlier text
  useEffect(() => { // after a detail was put in: the cursor goes behind it
    if (caret.current === null) return;
    area.current?.focus();
    area.current?.setSelectionRange(caret.current, caret.current);
    caret.current = null;
  }, [body]);
  const insert = (slot: string) => {
    const from = area.current?.selectionStart ?? body.length, to = area.current?.selectionEnd ?? from;
    caret.current = from + slot.length + 2;
    setBody(`${body.slice(0, from)}{${slot}}${body.slice(to)}`);
  };
  const save = async () => {
    setSaving(true); setError(null);
    try { await onSave(channel === "email" ? subject : null, body); }
    catch (e) { setError(failure(e)); setSaving(false); }
  };
  return (
    <Modal title={title} sub={`${t(CHANNEL[channel])} · ${t(LANG[language])}. ${note}`} onClose={onClose}>
      {channel === "email" && <label className="field">{t("Subject")}<input className="input" maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} /></label>}
      <label className="field">{channel === "call" ? t("Call script") : t("Message")}
        <textarea ref={area} className="input tpl__text" rows={channel === "email" ? 8 : 5} maxLength={2000} value={body} onChange={(e) => setBody(e.target.value)} /></label>
      <div className="slots" role="group" aria-label={t("Put in a patient detail")}>
        {Object.entries(DETAIL).filter(([key]) => channel !== "call" || !key.endsWith("_link")).map(([key, name]) => <button key={key} type="button" className="slot slot--btn" disabled={missing.includes(key)}
          title={missing.includes(key) ? t("The clinic has not added this link in its Settings") : undefined} onClick={() => insert(key)}>+ {t(name)}</button>)}
      </div>
      <p className="table__sub">{channel === "call" ? t("Our system fills these in for each patient, and the clinic's staff read the script out on the phone. No links, prices, promises or medicine names.")
        : t("Our system fills these in for each patient and adds the opt-out line. No prices, promises or medicine names.")}
        {channel === "whatsapp" && ` ${t("WhatsApp also checks the wording. It refuses a message that starts with a detail, has two details side by side or has empty lines.")}`}</p>
      {body.trim() && values && <div className="tpl__example"><div className="table__sub">{t("Example, with a made-up patient")}</div><div className="tpl__body"><Filled text={body} values={values} /></div></div>}
      {error && <div className="form-error" role="alert">{error}</div>}
      <div className="modal__actions">
        <button className="conn__btn" onClick={onClose}>{t("Cancel")}</button>
        <button className="conn__btn conn__btn--primary tpl__primary" onClick={save}
          disabled={saving || !body.trim() || (channel === "email" && !subject.trim()) || (!ready && body === b0 && subject === s0)}>{saving ? t("Saving…") : t("Save for approval")}</button>
      </div>
    </Modal>
  );
}
