"use client";
import { useMedicineGuard } from "@/components/medicine";
import Link from "next/link";
import { useCan } from "@/components/me";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { post, useApi, money } from "@/lib/api";
import { PermissionLink } from "@/components/permission";
import { useToast } from "@/components/toast";
import { Chips, Crumb, Empty, ErrorState, Loading, Modal } from "@/components/ui";
import { EditWhy, NOTHING_SAID, saidBody } from "@/components/edit-why";
import { HowMade, type Made } from "@/components/how-made";
import { T, locale, useT } from "@/lib/i18n";

type Channel = "sms" | "email" | "whatsapp" | "call";
type Card = {
  id: string; patient: { id: string; name: string }; context: string; variant: string;
  badge: { label: string; type: string }; action: string; channel: Channel | "in_person"; status: string; kind: string;
  preview: { type: "message" | "context"; label?: string; text: string };
  subject: string | null; call_script: string | null; primary_label: string; secondary_label: string;
  ready: boolean; edited: boolean; takes_feedback: boolean; block_reason: string | null;
  score: number | null; reason: string; attempts: number; attempted_at: string | null; contacted_at: string | null;
  booked_at: string | null; skip_reason: string | null; call_outcome: string | null;
  channels: { key: Channel; label: string; available: boolean; reason: string | null }[];
  selected: string[];
  previews: { channel: Channel; label: string; text: string; subject?: string | null; script?: string | null; made?: Made | null }[];
};
type Today = {
  heading: string; sub: string; counts: { today: number; contacted: number; booked: number; skipped: number };
  cards: Card[]; footer: { completed_today: number; bookings_revenue: number };
  bulk: { total: number; sms: number; email: number; whatsapp: number; both: number; ids: string[]; email_problem: string | null };
};
type BulkResult = { sent: number; messages: number; skipped: { reason: string; count: number }[] };
type BulkAsk = { channel: "sms" | "email" | "whatsapp" | "both"; ids: string[] | null; reach: number; total: number };
type View = "today" | "contacted" | "booked" | "skipped";

const SKIP_REASONS = [
  { key: "wrong_number", label: T("Wrong number") },
  { key: "not_interested", label: T("Not interested") },
  { key: "other", label: T("Other") },
] as const;
const CALL_RESULTS = [
  { key: "reached", label: T("Spoke with the patient") },
  { key: "left_voicemail", label: T("Left a voicemail") },
  { key: "no_answer", label: T("No answer") },
  { key: "wrong_number", label: T("Wrong number") },
  { key: "not_interested", label: T("Not interested") },
] as const;

export default function TodayPage() {
  const { t, tn, ts } = useT();
  const WORD = { sms: [t("text"), t("texts")], email: [t("email"), t("emails")], whatsapp: [t("WhatsApp message"), t("WhatsApp messages")], both: [t("text + email"), t("texts + emails")] } as const;
  const [view, setView] = useState<View>("today");
  const can = useCan();
  const canBulk = can("messages.bulk_send");
  const { data, error, loading, reload } = useApi<Today>(`/today?view=${view}`);
  // Drafts are written in the background. While any card is still waiting for its draft, look again every 3 seconds
  // so its buttons appear without a manual reload.
  const waiting = !!data?.cards.some((c) => c.status === "pending_ai");
  useEffect(() => {
    if (!waiting) return;
    const h = setInterval(() => { void reload(); }, 3000);
    return () => clearInterval(h);
  }, [waiting, reload]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const toast = useToast();

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); toast(ok); setSelected(new Set()); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); await reload(); }
  };
  // A clinic without a WhatsApp number does not see the channel at all.
  const hasWhatsApp = !!data?.cards.some((c) => c.channels.some((o) => o.key === "whatsapp"));
  const bulk = () => run(() => post("/actions/approve-bulk", { ids: [...selected] }), t("{n} approved", { n: selected.size }));

  // Bulk Text / Email: switch every chosen card to that channel and send. Consent is checked per patient.
  const [ask, setAsk] = useState<BulkAsk | null>(null);
  const [sending, setSending] = useState(false);
  const sendBulk = async () => {
    if (!ask) return;
    setSending(true);
    try {
      // "Everyone" means everyone on the list, never cards that are not shown.
      const r = await post<BulkResult>("/actions/bulk-send", { channel: ask.channel, ids: ask.ids ?? data?.bulk.ids ?? [] });
      const skipped = r.skipped.reduce((n, s) => n + s.count, 0);
      toast(t("{messages} to {patients} approved and sending", { messages: tn(r.messages, "{n} message", "{n} messages"), patients: tn(r.sent, "{n} patient", "{n} patients") }) +
        (skipped ? ` · ${t("{n} skipped ({why})", { n: skipped, why: r.skipped.map((s) => ts(s.reason.toLowerCase())).join(", ") })}` : ""));
      setAsk(null); setSelected(new Set()); await reload();
    } catch (e) { toast(e instanceof Error ? e.message : t("Bulk send failed"), true); }
    finally { setSending(false); }
  };

  const chips: { key: View; label: string }[] = [
    { key: "today", label: t("Today ({n})", { n: data?.counts.today ?? 0 }) },
    { key: "contacted", label: t("Contacted ({n})", { n: data?.counts.contacted ?? 0 }) },
    { key: "booked", label: t("Booked ({n})", { n: data?.counts.booked ?? 0 }) },
    { key: "skipped", label: t("Skipped ({n})", { n: data?.counts.skipped ?? 0 }) },
  ];

  return (
    <section className="page page--active">
      <Crumb items={[t("Workspace"), t("Today")]} />
      <h1 className="h1">{data ? ts(data.heading) : t("Today")}</h1>
      <div className="sub">{data ? ts(data.sub) : " "}</div>
      <Chips items={chips} value={view} onChange={(v) => { setView(v); setSelected(new Set()); }} />

      {canBulk && data && view === "today" && data.bulk.total > 0 && (
        <div className="bulksend">
          <div className="bulksend__text">
            <strong>{t("Send to everyone waiting")}</strong>
            <span>{tn(data.bulk.total, "{n} patient", "{n} patients")} · {data.bulk.sms || data.bulk.email || data.bulk.whatsapp ? t("Messages are ready · patients without consent are skipped") : t("No message is ready to send yet")}</span>
          </div>
          <div className="bulksend__btns">
            <button className="bulksend__btn" disabled={!data.bulk.sms}
              onClick={() => setAsk({ channel: "sms", ids: null, reach: data.bulk.sms, total: data.bulk.total })}>
              {t("Text everyone")} <span className="bulksend__count">{data.bulk.sms}</span>
            </button>
            <button className="bulksend__btn" disabled={!data.bulk.email || !!data.bulk.email_problem}
              title={data.bulk.email_problem ?? undefined}
              onClick={() => setAsk({ channel: "email", ids: null, reach: data.bulk.email, total: data.bulk.total })}>
              {t("Email everyone")} <span className="bulksend__count">{data.bulk.email}</span>
            </button>
            {hasWhatsApp && <button className="bulksend__btn" disabled={!data.bulk.whatsapp}
              onClick={() => setAsk({ channel: "whatsapp", ids: null, reach: data.bulk.whatsapp, total: data.bulk.total })}>
              {t("WhatsApp everyone")} <span className="bulksend__count">{data.bulk.whatsapp}</span>
            </button>}
            <button className="bulksend__btn" disabled={!data.bulk.both}
              title={t("Each patient gets every message they allow: text, email or both")}
              onClick={() => setAsk({ channel: "both", ids: null, reach: data.bulk.both, total: data.bulk.total })}>
              {t("Text + email everyone")} <span className="bulksend__count">{data.bulk.both}</span>
            </button>
          </div>
        </div>
      )}

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={6} height={230} /> : data && (
        data.cards.length === 0 ? (
          <Empty title={view === "today" ? t("You are all caught up") : t("Nothing here")}
            text={view === "today" ? t("The list fills again tomorrow with the patients who matter most.") : undefined} />
        ) : (
          <div className="notes">
            {data.cards.map((c) => (
              <Note key={c.id} card={c} view={view}
                checked={selected.has(c.id)}
                onCheck={(on) => setSelected((s) => { const n = new Set(s); if (on) n.add(c.id); else n.delete(c.id); return n; })}
                run={run} refresh={reload} />
            ))}
          </div>
        )
      )}

      {ask && (
        <Modal title={ask.channel === "both"
            ? (ask.ids ? t("Send a text and email?") : t("Send everyone a text and email?"))
            : (ask.ids ? t("Send a {what}?", { what: WORD[ask.channel][0] }) : t("Send everyone a {what}?", { what: WORD[ask.channel][0] }))}
          sub={ask.ids
            ? t("{patients} will get the {what} on their card. Anyone without {what} consent is skipped.", {
                patients: tn(ask.ids.length, "{n} selected patient", "{n} selected patients"), what: WORD[ask.channel][0] })
            : ask.channel === "both"
              ? t("{reach} of {total} waiting patients will get every message they allow: a text, an email, or both. The other {rest} have no text or email consent and stay on your list.", { reach: ask.reach, total: ask.total, rest: ask.total - ask.reach })
              : t("{reach} of {total} waiting patients will get the {what} on their card. The other {rest} have no {what} consent, contact or approved message and stay on your list.", { reach: ask.reach, total: ask.total, what: WORD[ask.channel][0], rest: ask.total - ask.reach })}
          onClose={() => !sending && setAsk(null)}>
          <ul className="bulksend__checks">
            <li>{t("Each message comes from an approved template, filled in for that patient")}</li>
            <li>{t("Consent, the 7-day limit and quiet hours are checked before anything goes out")}</li>
            <li>{t("Patients replying STOP are opted out automatically")}</li>
          </ul>
          <div className="modal__actions">
            <button className="conn__btn" onClick={() => setAsk(null)} disabled={sending}>{t("Cancel")}</button>
            <button className="conn__btn conn__btn--primary" onClick={sendBulk} disabled={sending || ask.reach === 0}>
              {sending ? t("Sending…") : ask.channel === "both" ? t("Send to {patients}", { patients: tn(ask.reach, "{n} patient", "{n} patients") })
                : ask.ids ? t("Send {what}", { what: WORD[ask.channel][ask.reach === 1 ? 0 : 1] })
                : t("Send {n} {what}", { n: ask.reach, what: WORD[ask.channel][ask.reach === 1 ? 0 : 1] })}
            </button>
          </div>
        </Modal>
      )}

      {canBulk && selected.size > 0 && (
        <div className="bulkbar" role="region" aria-label={t("Selected messages")}>
          <span>{tn(selected.size, "{n} message", "{n} messages")} {t("selected · checked for consent before sending")}</span>
          <span style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button className="bulkbar__clear" onClick={() => setSelected(new Set())}>{t("Clear")}</button>
            <button className="bulkbar__clear" onClick={() => setAsk({ channel: "sms", ids: [...selected], reach: selected.size, total: selected.size })}>{t("As text")}</button>
            <button className="bulkbar__clear" disabled={!!data?.bulk.email_problem} title={data?.bulk.email_problem ?? undefined}
              onClick={() => setAsk({ channel: "email", ids: [...selected], reach: selected.size, total: selected.size })}>{t("As email")}</button>
            {hasWhatsApp && <button className="bulkbar__clear" onClick={() => setAsk({ channel: "whatsapp", ids: [...selected], reach: selected.size, total: selected.size })}>{t("As WhatsApp")}</button>}
            <button className="bulkbar__clear" onClick={() => setAsk({ channel: "both", ids: [...selected], reach: selected.size, total: selected.size })}>{t("Text + email")}</button>
            <button className="cta-btn" onClick={bulk}>{t("Approve & send {n}", { n: selected.size })}</button>
          </span>
        </div>
      )}

      {data && (
        <div style={{ marginTop: "1.5rem", padding: "14px 16px", border: "1px solid var(--av-border)", borderRadius: 12, background: "var(--av-surface)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
            <span style={{ color: "var(--av-text)", fontWeight: 500 }}>{t("{n} completed today", { n: data.footer.completed_today })}</span> · {t("{amount} in bookings", { amount: money(data.footer.bookings_revenue) })}
          </div>
        </div>
      )}
    </section>
  );
}

/* Keeps every card about the same height: long text is cut after a few lines, with a Show more link. */
function Clamp({ children, lines = 4 }: { children: React.ReactNode; lines?: number }) {
  const { t } = useT();
  const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [long, setLong] = useState(false);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || open) return;
    const check = () => setLong(el.scrollHeight > el.clientHeight + 1);
    check();
    const ro = new ResizeObserver(check);
    ro.observe(el);
    return () => ro.disconnect();
  }, [open, children]);
  return (
    <>
      <div ref={ref} className={open ? undefined : "clamp"} style={open ? undefined : { WebkitLineClamp: lines }}>{children}</div>
      {(long || open) && (
        <button type="button" className="note__link" onClick={() => setOpen((v) => !v)}>{open ? t("Show less") : t("Show more")}</button>
      )}
    </>
  );
}

function Note({ card: c, view, checked, onCheck, run, refresh }: {
  card: Card; view: View; checked: boolean; onCheck: (on: boolean) => void;
  run: (fn: () => Promise<unknown>, ok: string) => Promise<void>; refresh: () => Promise<void>;
}) {
  const { t, ts, mt, show } = useT();
  const NAMES: Record<Channel, string> = { sms: t("text"), email: t("email"), whatsapp: "WhatsApp", call: t("call") };
  const [editing, setEditing] = useState(false);
  const [showScript, setShowScript] = useState(false);
  const own = c.ready ? c.preview.text : "";  // what the edit box starts with: empty when there is no message yet
  const [text, setText] = useState(own);
  const [said, setSaid] = useState(NOTHING_SAID);
  const [busy, setBusy] = useState(false);
  const [writing, setWriting] = useState<string | null>(null);  // shown while the card changes
  const toast = useToast();
  const { guard, dialog } = useMedicineGuard();
  useEffect(() => { setText(own); setEditing(false); setSaid(NOTHING_SAID); }, [own, c.channel]);

  const can = useCan();
  const canSend = can("messages.send");
  const open = canSend && c.status === "awaiting_approval" && view === "today";
  const [asking, setAsking] = useState<"skip" | "call" | null>(null);
  const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(locale(), { day: "numeric", month: "short" }) : "");
  const needsReason = c.kind === "outreach";
  const picks = (c.selected ?? []) as string[];
  const messages = picks.filter((k): k is Exclude<Channel, "call"> => k === "sms" || k === "email" || k === "whatsapp");
  const withCall = picks.includes("call");
  const fixed = messages[0] === "whatsapp";  // WhatsApp approved the exact wording, so it cannot be edited
  const isTask = messages.length === 0;  // call only, or an in-person talking point: a person does it
  const selectable = open && !isTask && can("messages.bulk_send");  // only messages can be sent in bulk
  const canPick = open && c.channels.length > 0;
  const variant = c.variant !== "standard" ? ` note--${c.variant}` : "";

  const nothingYet = c.status === "pending_ai" ? t("Preparing the message…") : fixed ? t("No approved WhatsApp message fits this patient yet. Choose another way to reach them.") : t("No approved message fits this patient yet. Write your own, or call them.");

  const act = async (fn: () => Promise<unknown>, ok: string) => { setBusy(true); await run(fn, ok); setBusy(false); };
  const sendLabel = messages.length
    ? t("Send {what}", { what: messages.map((m) => NAMES[m]).join(" + ") })
    : ts(c.primary_label);
  const primary = () => isTask
    ? (needsReason && c.channel === "call" ? setAsking("call")
      : act(() => post(`/actions/${c.id}/called`, { outcome: c.channel === "in_person" ? "flagged" : "reached" }),
          c.channel === "in_person" ? t("Flagged for the next visit") : t("Marked as called")))
    : act(() => guard((confirm_medicine) => post(`/actions/${c.id}/approve`, { ...(editing ? { body: text, ...saidBody(said) } : {}), confirm_medicine })),
        t("{what} approved. Sending now.", { what: messages.map((m) => NAMES[m][0].toUpperCase() + NAMES[m].slice(1)).join(t(" and ")) }) +
        (withCall ? ` ${t("Call task added.")}` : ""));

  // Tick any mix of Text / Email / Call. Each version is already on the card, so this is instant.
  const toggle = async (key: Channel) => {
    if (busy) return;
    const next = picks.includes(key) ? picks.filter((k) => k !== key) : [...picks, key];
    if (!next.length) { toast(t("Keep at least one way to reach the patient")); return; }
    setBusy(true); setWriting(t("Getting the drafts ready…"));
    try {
      await post(`/actions/${c.id}/channels`, { channels: next });
      if (!next.some((k) => k !== "call")) onCheck(false);  // call-only cards are not sent in bulk
      await refresh();
    } catch (e) { toast(e instanceof Error ? e.message : t("Could not change"), true); }
    finally { setBusy(false); setWriting(null); }
  };
  const rewrite = async () => {
    setBusy(true); setWriting(t("Choosing another message…"));
    try {
      const r = await post<{ rewrite: string }>(`/actions/${c.id}/rewrite`);
      toast(r.rewrite === "ok" ? t("Another message is on the card") : r.rewrite === "no_other" ? t("No other approved message fits this patient") : t("No approved message fits this patient yet. Write your own, or call them."));
      await refresh();
    } catch (e) { toast(e instanceof Error ? e.message : t("Could not change"), true); }
    finally { setBusy(false); setWriting(null); }
  };

  return (
    <article className={`note${variant}`}>
      <div className="note__top">
        {/* Ticking a card adds it to the bulk bar. Call-only cards have no box: a person makes the call. */}
        {selectable && (
          <input type="checkbox" className="note__check" checked={checked}
            title={t("Select to send several cards at once")}
            onChange={(e) => onCheck(e.target.checked)} aria-label={t("Select {name}", { name: c.patient.name })} />
        )}
        <div className="note__identity">
          <div className="note__name"><Link href={`/patients/${c.patient.id}`} className="name-link">{c.patient.name}</Link></div>
          <PermissionLink patientId={c.patient.id} />
          <div className="note__context">{show(c.context)}</div>
        </div>
        <span className={`note__badge badge--${c.badge.type}`}>{ts(c.badge.label)}</span>
      </div>
      {c.score != null && c.kind === "outreach" && (
        <div className="note__context" style={{ marginBottom: 6 }}>
          <strong>{t("Score {n}", { n: c.score })}</strong>{c.reason ? ` · ${ts(c.reason)}` : ""}
        </div>
      )}
      {view === "contacted" && <div className="note__context" style={{ marginBottom: 6 }}>{t("Contacted {date}", { date: day(c.contacted_at) })}</div>}
      {view === "booked" && <div className="note__context" style={{ marginBottom: 6 }}>{t("Booked after we contacted them ({date})", { date: day(c.booked_at) })}</div>}
      {view === "skipped" && <div className="note__context" style={{ marginBottom: 6 }}>
        {t("Skipped: {why}", { why: t(SKIP_REASONS.find((r) => r.key === c.skip_reason)?.label ?? "Other") })}</div>}
      {open && c.attempts > 0 && (
        <div className="note__context" style={{ marginBottom: 6 }}>
          {t("Tried {n} time(s), no answer. Last try {date}.", { n: c.attempts, date: day(c.attempted_at) })}</div>
      )}
      <div className="note__action"><span className="note__action-label">{t("Action:")}</span> {show(c.action)}</div>

      {canPick && (
        <div className="note__reach">
          <span className="note__reach-label">{t("Reach out by")}</span>
          <div className="note__channels" role="group" aria-label={t("How to reach {name}", { name: c.patient.name })}>
            {c.channels.map((o) => {
              const on = picks.includes(o.key);
              return (
                <button key={o.key} type="button" aria-pressed={on}
                  className={`note__channel${on ? " note__channel--on" : ""}`}
                  disabled={!o.available || busy}
                  title={o.reason ? ts(o.reason) : (on ? t("Remove {what}", { what: NAMES[o.key] }) : t("Add {what}", { what: NAMES[o.key] }))}
                  aria-label={o.available ? ts(o.label) : t("{what}, not available: {why}", { what: ts(o.label), why: ts(o.reason) })}
                  onClick={() => toggle(o.key)}>
                  <span className="note__tick" aria-hidden="true">{on ? "✓" : "+"}</span>{ts(o.label)}
                </button>
              );
            })}
          </div>
          {c.ready && !isTask && <button type="button" className="note__rewrite" onClick={rewrite} disabled={busy} title={t("Pick another approved message for this patient")}>
            {t("Another message")}
          </button>}
        </div>
      )}
      {canPick && c.channels.some((o) => !o.available) && (
        <div className="note__reach-why">{c.channels.filter((o) => !o.available).map((o) => `${ts(o.label)}: ${ts(o.reason)}`).join(" · ")}</div>
      )}

      {dialog}
      {writing ? (
        <div className="note__preview note__preview--plain note__writing" aria-live="polite">{writing}</div>
      ) : editing ? (
        <div className="note__preview note__preview--plain">
          <span className="note__preview-label">{t("Edit {what}:", { what: NAMES[messages[0] ?? "sms"] })}</span>
          <textarea className="note__edit" value={text} maxLength={c.channel === "email" ? 3000 : 1000} onChange={(e) => setText(e.target.value)} aria-label={t("Edit message")} />
          {c.takes_feedback && text.trim() !== own.trim() && <EditWhy value={said} onChange={setSaid} />}
        </div>
      ) : c.previews?.length ? (
        <div className="note__drafts">
          {c.previews.map((pv) => (
            <div key={pv.channel} className={pv.channel === "call" ? "note__preview note__preview--plain" : "note__preview"}>
              {c.previews.length > 1 && <span className="note__pill">{ts(pv.label)}</span>}
              {pv.channel === "email" && pv.subject && <div className="note__subject">{t("Subject:")} {mt(pv.subject)}</div>}
              {pv.channel === "call"
                ? <><Clamp lines={3}><span className="note__preview-label">{t("Why call:")}</span> {show(pv.text)}</Clamp>
                    {messages.length > 0 && pv.script && (
                      <button type="button" className="note__link" onClick={() => setShowScript((v) => !v)}>
                        {showScript ? t("Hide call script") : t("Show call script")}</button>
                    )}
                    {(showScript || messages.length === 0) && pv.script &&
                      <div className="note__script" style={{ marginTop: 8 }}><span className="note__preview-label">{t("Script:")}</span> {mt(pv.script)}<HowMade made={pv.made} call /></div>}</>
                : pv.text ? <><Clamp>&ldquo;{mt(pv.text)}&rdquo;</Clamp><HowMade made={pv.made} /></> : <span className="note__none">{nothingYet}</span>}
            </div>
          ))}
        </div>
      ) : (
        <div className={c.preview.type === "context" ? "note__preview note__preview--plain" : "note__preview"}>
          {c.preview.type === "context"
            ? <><span className="note__preview-label">{ts(c.preview.label)}</span> {show(c.preview.text)}</>
            : <>{c.channel === "email" && c.subject && <div className="note__subject">{t("Subject:")} {mt(c.subject)}</div>}{c.ready ? <Clamp>&ldquo;{mt(c.preview.text)}&rdquo;</Clamp> : <span className="note__none">{nothingYet}</span>}</>}
          {showScript && c.call_script && <div className="note__script" style={{ marginTop: 8, fontStyle: "normal" }}><span className="note__preview-label">{t("Script:")}</span> {mt(c.call_script)}</div>}
        </div>
      )}

      {c.block_reason && c.block_reason !== "no_template" && open && <div className="note__context" style={{ marginBottom: 8 }}>{t("Not sent: {why}", { why: ts(c.block_reason.replace(/_/g, " ")) })}</div>}

      {open && messages.includes("whatsapp") && c.ready && (
        <div className="note__context" style={{ marginBottom: 8 }}>{t("The WhatsApp message goes out exactly as shown. To write your own words, use a text or an email.")}</div>
      )}
      {open && !isTask && withCall && (
        <div className="note__context" style={{ marginBottom: 8 }}>{t("A call task for staff is added after sending.")}</div>
      )}
      {canSend && view === "skipped" && (
        <div className="note__buttons">
          <button className="note__btn note__btn--secondary" disabled={busy}
            onClick={() => act(() => post(`/actions/${c.id}/restore`), t("Back on the list for the next fill"))}>{t("Restore")}</button>
        </div>
      )}
      {open && (
        <div className="note__buttons">
          <button className="note__btn note__btn--primary" onClick={primary}
            disabled={busy || (editing ? !text.trim() : !c.ready)}>{sendLabel}</button>
          {fixed ? null : isTask ? (
            c.channel !== "in_person" && !c.previews?.length && (
              <button className="note__btn note__btn--secondary" onClick={() => setShowScript((s) => !s)} disabled={busy}>{t("Script")}</button>
            )
          ) : (
            <button className="note__btn note__btn--secondary" onClick={() => { setText(own); setSaid(NOTHING_SAID); setEditing((e) => !e); }} disabled={busy}>
              {editing ? t("Cancel") : c.ready || isTask ? t("Edit") : t("Write your own")}</button>
          )}
          <button className="note__btn note__btn--secondary" disabled={busy} aria-label={t("Skip {name}", { name: c.patient.name })}
            onClick={() => needsReason ? setAsking("skip") : act(() => post(`/actions/${c.id}/skip`), t("Skipped"))}>{t("Skip")}</button>
        </div>
      )}

      {asking && (
        <Modal title={asking === "skip" ? t("Why skip {name}?", { name: c.patient.name }) : t("How did the call go?")}
          sub={asking === "skip" ? t("They leave Today and will not come back by themselves. You can restore them from Skipped.") : undefined}
          onClose={() => setAsking(null)}>
          <div style={{ display: "grid", gap: 8, marginTop: 12 }}>
            {(asking === "skip" ? SKIP_REASONS : CALL_RESULTS).map((r) => (
              <button key={r.key} className="conn__btn" disabled={busy}
                onClick={async () => {
                  setAsking(null);
                  if (asking === "skip") await act(() => post(`/actions/${c.id}/skip`, { reason: r.key }), t("Skipped"));
                  else await act(() => post(`/actions/${c.id}/called`, { outcome: r.key }),
                    r.key === "no_answer" ? t("Noted. The patient stays on Today.") : r.key === "wrong_number" || r.key === "not_interested" ? t("Moved to Skipped") : t("Marked as called"));
                }}>{t(r.label)}</button>
            ))}
          </div>
        </Modal>
      )}
    </article>
  );
}
