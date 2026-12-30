"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { useCan } from "@/components/me";
import { useToast } from "@/components/toast";
import { Crumb, Empty, ErrorState, Loading, Metric, Modal } from "@/components/ui";
import { ClientFileModal } from "@/components/client-file-upload";
import { EditWhy, NOTHING_SAID, type Said, saidBody } from "@/components/edit-why";
import { HowMade, type Made } from "@/components/how-made";
import { locale, T, useT } from "@/lib/i18n";

type Step = { step: string; name: string; at: string; action_id: string | null; status: string; channel: string | null; draft: string | null; takes_feedback?: boolean; subject: string | null; script?: string | null; outcome?: string | null; attempts?: number; note?: string | null; made?: Made | null };
type Row = {
  id: string; patient_id: string; name: string; contact: { sms: boolean; email: boolean; phone: boolean; whatsapp?: boolean };  // no whatsapp: the clinic has not connected it
  family: string; service: string; last_visit: string; interval_days: number; due_on: string; days_until_due: number;
  next_appt: string | null; stage: string; paused: boolean; steps: Step[]; next_step: string | null; next_step_name: string | null; no_consent?: boolean; prepare_step?: string | null;
};
type Anchor = "after_visit" | "before_due" | "after_due";
type WorkflowStep = { id?: string; name: string; anchor: Anchor; days: number; action: "message" | "call"; enabled: boolean; instructions: string };
type Workflow = { steps: WorkflowStep[]; daily_limit: number; dormant_days: number };
type PlanStep = { id: string; name: string; action: string };
type Page = {
  metrics: { active: number; due_7d: number; overdue: number; rebooked_30d: number; waiting_approval: number; ready_today: number | null };
  counts: Record<string, number>; rows: Row[]; workflow: Workflow; plan: PlanStep[];
  last_import: { filename: string; at: string; stats: Record<string, number> } | null;
};
type Service = { id: string; name: string; category: string | null; family: string; interval_days: number | null; is_addon: boolean; enabled: boolean; source: string; reason: string; visits: number };

const STAGE_LABEL: Record<string, string> = {
  thanks: T("Just visited"), waiting: T("Waiting"), due_soon: T("Due soon"), due: T("Due now"), overdue: T("Overdue"),
  lapsed: T("Lapsed"), rebooked: T("Rebooked"), paused: T("Paused"),
};
const STAGE_BADGE: Record<string, string> = { thanks: "growth", due_soon: "watch", due: "high", overdue: "critical", rebooked: "upsell", waiting: "neutral", lapsed: "neutral", paused: "neutral" };
// The default step names, so they show translated; names the clinic types show as typed.
const DEFAULT_STEP_NAMES = [T("Thank-you"), T("Reminder"), T("Follow-up"), T("Call")];
const STATUS_LABEL: Record<string, string> = {
  pending_ai: T("Preparing"), awaiting_approval: T("To approve"), approved: T("Approved"), sent: T("Sent"),
  replied: T("Replied"), done: T("Done"), skipped: T("Skipped"), blocked: T("Not sent"), failed: T("Failed"), withdrawn: T("Withdrawn"), unknown: T("Unknown"),
};
const FILTERS = ["today", "action", "thanks", "due_soon", "due", "overdue", "waiting", "rebooked", "lapsed", "paused", "all"] as const;

// How a front-desk call went. "Not interested" also stops the reminders for this client.
const CALL_RESULTS = [
  { key: "reached", label: T("Spoke with the client") },
  { key: "booked", label: T("Booked the next session") },
  { key: "left_voicemail", label: T("Left a voicemail") },
  { key: "no_answer", label: T("No answer (try again later)") },
  { key: "declined", label: T("Not interested: stop the reminders") },
] as const;
const OUTCOME_LABEL: Record<string, string> = Object.fromEntries(CALL_RESULTS.map((r) => [r.key, r.label]));

const short = (name: string) => (name.length > 28 ? `${name.slice(0, 18)}…${name.slice(-8)}` : name);

function useDate() {
  return (iso: string | null | undefined) => (iso ? new Date(iso + "T12:00:00").toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric" }) : "–");
}

export default function NurturePage() {
  const { t, tn } = useT();
  const can = useCan();
  const owner = can("templates.manage");
  const canImport = can("data.import");
  const [tab, setTab] = useState<"clients" | "services" | "workflow">("clients");
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("today");
  const { data, error, loading, reload } = useApi<Page>(`/nurture${filter === "all" ? "" : `?stage=${filter}`}`);
  const [importing, setImporting] = useState(false);
  const [running, setRunning] = useState(false);
  const toast = useToast();
  const m = data?.metrics;

  // Drafts are written in the background: look again while any step is still being written.
  const writing = data?.rows.some((r) => r.steps.some((s) => s.status === "pending_ai"));
  useEffect(() => {
    if (!writing) return;
    const id = setTimeout(() => void reload(), 4000);
    return () => clearTimeout(id);
  }, [writing, data, reload]);

  const run = async () => {
    setRunning(true);
    try {
      const r = await post<{ created: number }>("/nurture/run");
      toast(r.created ? tn(r.created, "{n} client to contact today. The draft is being written; approve it below.", "{n} clients to contact today. The drafts are being written; approve them below.") : t("Nobody new to contact today. Everyone is up to date."));
      await reload();
    } catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
    finally { setRunning(false); }
  };

  const empty = data && !data.last_import && data.rows.length === 0 && filter === "action";

  return (
    <section className="page page--active">
      <Crumb items={[t("Workspace"), t("Daily"), t("Nurture")]} />
      <div className="nurture__head">
        <div>
          <h1 className="h1">{t("Nurture")}</h1>
          <div className="sub">{t("Keep every client on their treatment cycle with steps you choose. By default: a thank-you after each visit, a reminder before the next session is due, then a follow-up and a call from the front desk. Every morning the app finds who is due a step and prepares a draft for you to approve.")}</div>
        </div>
        <div className="nurture__actions">
          {canImport && <button className="table__btn table__btn--ghost" onClick={() => setImporting(true)}><i className="ti ti-upload" /> {t("Import client file")}</button>}
          {can("messages.send") && <button className="table__btn" onClick={run} disabled={running || !!empty}
            title={t("Checks every client and prepares today's thank-yous, reminders and calls as drafts to approve. This also runs every morning by itself.")}>
            <i className="ti ti-sparkles" /> {running ? t("Checking…") : t("Find who to contact today")}
          </button>}
        </div>
      </div>

      <div className="metrics">
        <Metric label={t("Clients in a cycle")} value={m ? String(m.active) : "–"} delta={data?.last_import ? t("Last import: {file}", { file: short(data.last_import.filename) }) : null} />
        <Metric label={t("Due in the next 7 days")} value={m ? String(m.due_7d) : "–"} />
        <Metric label={t("Due or overdue")} value={m ? String(m.overdue) : "–"} down={!!m?.overdue} />
        <Metric label={t("Rebooked in 30 days")} value={m ? String(m.rebooked_30d) : "–"} delta={m?.waiting_approval ? t("{n} messages to approve", { n: m.waiting_approval }) : null} />
      </div>

      {empty ? (
        <div className="card nurture__empty">
          <i className="ti ti-file-spreadsheet" aria-hidden="true" />
          <div>
            <div className="card__title">{t("Start with your client file")}</div>
            <p>{t("Export your appointments from your booking software (Planity, Fresha, Zenoti or a spreadsheet) as Excel or CSV, in French or English. The same upload fills Dormant patients and Nurture, and is also in Settings > Connections.")}</p>
            {canImport ? <button className="table__btn" onClick={() => setImporting(true)}>{t("Import client file")}</button> : <p>{t("Ask the account owner to import it.")}</p>}
          </div>
        </div>
      ) : (
        <>
          <div className="chips" role="tablist" style={{ marginBottom: "1rem" }}>
            {([["clients", t("Clients")], ["services", t("Services & intervals")], ["workflow", t("Workflow")]] as const).map(([k, label]) => (
              <button key={k} role="tab" aria-selected={tab === k} className={`chip${tab === k ? " chip--active" : ""}`} onClick={() => setTab(k)}>{label}</button>
            ))}
          </div>
          {tab === "clients" && (
            <>
              <div className="chips nurture__filters">
                {FILTERS.map((k) => {
                  const n = k === "all" ? null : k === "action" ? (data ? ["thanks", "due_soon", "due", "overdue"].reduce((s, x) => s + (data.counts[x] ?? 0), 0) : null) : data?.counts[k];
                  const label = k === "all" ? t("All") : k === "today" ? t("To do today") : k === "action" ? t("Needs attention") : t(STAGE_LABEL[k]);
                  return <button key={k} className={`chip${filter === k ? " chip--active" : ""}`} onClick={() => setFilter(k)}>{label}{n != null ? ` (${n})` : ""}</button>;
                })}
              </div>
              {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={56} /> : (
                <Journeys rows={data?.rows ?? []} plan={data?.plan ?? []} reload={reload} todayView={filter === "today"} />
              )}
            </>
          )}
          {tab === "services" && <Services owner={owner} onChange={reload} />}
          {tab === "workflow" && data && <WorkflowEditor owner={owner} value={data.workflow} onSaved={reload} />}
        </>
      )}
      {importing && <ClientFileModal onClose={() => setImporting(false)} onDone={() => { void reload(); }} />}
    </section>
  );
}

// ---------------------------------------------------------------------------

// The note colour follows the stage, like the cards on Today: green just visited, blue rebooked, red overdue.
const STAGE_NOTE: Record<string, string> = { thanks: " note--growth", rebooked: " note--upsell", overdue: " note--recovery" };

function Journeys({ rows, plan, reload, todayView }: { rows: Row[]; plan: PlanStep[]; reload: () => Promise<void>; todayView: boolean }) {
  const { t, tn, mt } = useT();
  const fmt = useDate();
  const toast = useToast();
  const canSend = useCan()("messages.send");
  const [busy, setBusy] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string; text: string; said: Said } | null>(null);  // the card whose draft is open for changes
  const [open, setOpen] = useState<Set<string>>(new Set());  // cards showing their whole draft or script
  const toggleOpen = (id: string) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const [logging, setLogging] = useState<{ row: Row; actionId: string; note: string } | null>(null);  // the call being logged
  if (rows.length === 0) return todayView
    ? <Empty title={t("Nothing to do today")} text={t("No draft waiting and no step due today. Clients come back here as their next step comes due.")} />
    : <Empty title={t("Nobody here")} text={t("Clients move between these lists as their next session comes due.")} />;

  const prepare = (r: Row) => act(r.id, `/nurture/journeys/${r.id}/prepare`, t("Prepared. The draft is being written."));
  const logCall = async (outcome: string) => {
    if (!logging) return;
    const { row, actionId, note } = logging;
    setLogging(null);
    setBusy(row.id);
    try {
      await post(`/actions/${actionId}/called`, { outcome, note });
      if (outcome === "declined") await post(`/nurture/journeys/${row.id}/pause`, { paused: true });
      toast(outcome === "no_answer" ? t("Noted. The call stays on the card to try again.") : outcome === "declined" ? t("Noted. Reminders stopped for this client.") : t("Call logged"));
      await reload();
    } catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
    finally { setBusy(null); }
  };

  const act = async (id: string, path: string, ok: string, body?: object) => {
    setBusy(id);
    try { await post(path, body); toast(ok); setEditing(null); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
    finally { setBusy(null); }
  };
  const another = async (id: string, actionId: string) => {
    setBusy(id);
    try {
      const x = await post<{ rewrite: string }>(`/actions/${actionId}/rewrite`);
      toast(x.rewrite === "ok" ? t("Another message is on the card") : x.rewrite === "no_other" ? t("No other approved message fits this patient") : t("No approved message fits yet. Write your own, or skip."));
      setEditing(null); await reload();
    } catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
    finally { setBusy(null); }
  };
  const due = (r: Row) => r.days_until_due > 0 ? tn(r.days_until_due, "in {n} day", "in {n} days")
    : r.days_until_due === 0 ? t("today") : tn(-r.days_until_due, "{n} day late", "{n} days late");

  return (
    <div className="notes nurture__notes">
      {rows.map((r) => {
        const latest = r.steps[r.steps.length - 1];
        const pending = r.steps.find((s) => s.status === "awaiting_approval" || s.status === "pending_ai");
        const isCall = pending?.channel === "call";
        const text = pending ? (isCall ? pending.script || pending.draft : pending.draft) : null;
        const edit = editing?.id === r.id ? editing : null;
        const steps = [...plan.map((p) => ({ id: p.id, name: p.name })),
          ...r.steps.filter((s) => !plan.some((p) => p.id === s.step)).map((s) => ({ id: s.step, name: s.name }))];
        return (
          <article key={r.id} className={`note nurture__note${STAGE_NOTE[r.stage] ?? ""}`}>
            <div className="note__top">
              <div className="note__identity">
                <div className="note__name"><Link href={`/patients/${r.patient_id}`} className="name-link">{r.name}</Link></div>
                <div className="note__context nurture__contact">
                  <i className={`ti ti-message${r.contact.sms ? "" : "-off"}`} title={r.contact.sms ? t("Can receive texts") : t("No text consent or number")} />
                  <i className={`ti ti-mail${r.contact.email ? "" : "-off"}`} title={r.contact.email ? t("Can receive emails") : t("No email consent or address")} />
                  {r.contact.whatsapp && <i className="ti ti-brand-whatsapp" title={t("Can receive WhatsApp messages")} />}
                  <i className={`ti ti-phone${r.contact.phone ? "" : "-off"}`} title={r.contact.phone ? t("Has a phone number") : t("No phone number")} />
                </div>
              </div>
              <span className={`note__badge badge--${STAGE_BADGE[r.stage] ?? "neutral"}`}>{t(STAGE_LABEL[r.stage] ?? r.stage)}</span>
            </div>
            <div className="note__action">
              <strong>{r.family}</strong>{r.service !== r.family ? <span className="note__action-label"> · {r.service}</span> : null}
            </div>
            <div className="note__context">
              {t("Next session due: {date}", { date: fmt(r.due_on) })} · {r.next_appt ? t("Booked for {date}", { date: fmt(r.next_appt) }) : due(r)}
            </div>
            <div className="note__context">{t("Last visit {date}", { date: fmt(r.last_visit) })} · {t("every {n} days", { n: r.interval_days })}</div>
            <div className="nurture__stepline">
              <div className="nurture__steps" aria-hidden="true">
                {steps.map((k) => {
                  const s = r.steps.find((x) => x.step === k.id);
                  const cls = !s ? "" : s.status === "skipped" || s.status === "withdrawn" ? " nurture__dot--skip" : ["sent", "done", "replied", "approved"].includes(s.status) ? " nurture__dot--done" : " nurture__dot--open";
                  return <span key={k.id} className={`nurture__dot${cls}`} title={`${t(k.name)}${s ? ` · ${t(STATUS_LABEL[s.status] ?? s.status)} · ${fmt(s.at)}` : ""}`} />;
                })}
              </div>
              <span className="note__context">
                {latest ? `${t(latest.name)} · ${latest.outcome && latest.status === "done" ? t(OUTCOME_LABEL[latest.outcome] ?? latest.outcome) : t(STATUS_LABEL[latest.status] ?? latest.status)}` : r.next_step_name ? t("Next: {step}", { step: t(r.next_step_name) }) : t("No step yet")}
                {r.no_consent && !pending ? ` · ${t("no text or email consent")}` : ""}
              </span>
            </div>
            {pending && (
              <div className={`note__preview${isCall ? " note__preview--plain" : ""}`}>
                <span className="note__preview-label">{isCall ? t("Call script") : `${t(pending.name)} · ${pending.channel === "email" ? t("Email") : pending.channel === "whatsapp" ? "WhatsApp" : t("Text message")}`}</span>
                {canSend && !isCall && pending.status === "awaiting_approval" && pending.action_id && (
                  <div className="nurture__channels" role="group" aria-label={t("Send as")}>
                    {([{ ch: "sms", name: t("Text"), no: t("No text consent or number"), ok: t("Will be sent as a text") },
                      { ch: "email", name: t("Email"), no: t("No email consent or address"), ok: t("Will be sent as an email") },
                      { ch: "whatsapp", name: "WhatsApp", no: t("No WhatsApp consent, no number, or a US number"), ok: t("Will be sent on WhatsApp") }] as const).map(({ ch, name, no, ok }) => {
                      const allowed = r.contact[ch];
                      if (allowed === undefined) return null;
                      return <button key={ch} type="button" className={`chip${pending.channel === ch ? " chip--active" : ""}`}
                        disabled={busy === r.id || !allowed || pending.channel === ch}
                        title={allowed ? undefined : no}
                        onClick={() => act(r.id, `/actions/${pending.action_id}/channel`, ok, { channel: ch })}>
                        {name}</button>;
                    })}
                    {pending.draft && <button type="button" className="chip" disabled={busy === r.id}
                      title={t("Pick another approved message for this patient")}
                      onClick={() => void another(r.id, pending.action_id!)}>{t("Another message")}</button>}
                  </div>
                )}
                {pending.subject && !isCall && <div className="nurture__subject">{mt(pending.subject)}</div>}
                {edit ? (
                  <>
                    <textarea className="note__edit" value={edit.text} maxLength={pending.channel === "email" ? 3000 : 1000} autoFocus
                      onChange={(e) => setEditing({ ...edit, text: e.target.value })} aria-label={t("Edit message")} />
                    {pending.takes_feedback && edit.text.trim() !== (pending.draft ?? "").trim() && <EditWhy value={edit.said} onChange={(said) => setEditing({ ...edit, said })} />}
                  </>
                ) : (
                  <>
                    <div className={`nurture__clamp${open.has(r.id) ? " nurture__clamp--open" : ""}`}>{text ? (isCall ? mt(text) : <>&ldquo;{mt(text)}&rdquo;</>) : pending.status === "pending_ai" ? t("Preparing the message…") : <span className="note__none">{pending.channel === "whatsapp" ? t("No approved WhatsApp message fits this patient yet. Choose another way to reach them.") : t("No approved message fits yet. Write your own, or skip.")}</span>}</div>
                    {text && text.length > 140 && (  // about four lines on a card
                      <button type="button" className="nurture__more" aria-expanded={open.has(r.id)} onClick={() => toggleOpen(r.id)}>
                        {open.has(r.id) ? t("Show less") : t("Show more")}</button>
                    )}
                    {text && !isCall && <HowMade made={pending.made} />}
                  </>
                )}
                {isCall && (pending.attempts ?? 0) > 0 && <div className="nurture__callnote">{tn(pending.attempts ?? 0, "Called once, no answer", "Called {n} times, no answer")}</div>}
                {isCall && pending.note && <div className="nurture__callnote">{t("Note: {text}", { text: pending.note })}</div>}
              </div>
            )}
            {canSend && <div className="note__buttons">
              {pending && pending.action_id && (isCall
                ? <button className="note__btn note__btn--primary" disabled={busy === r.id || pending.status !== "awaiting_approval"}
                    onClick={() => setLogging({ row: r, actionId: pending.action_id!, note: pending.note ?? "" })}>{t("Log the call")}</button>
                : <button className="note__btn note__btn--primary" disabled={busy === r.id || (edit ? !edit.text.trim() : !pending.draft)}
                    onClick={() => act(r.id, `/actions/${pending.action_id}/approve`, t("Approved. It will be sent within the sending rules."),
                      edit ? { body: edit.text, ...saidBody(edit.said) } : undefined)}>{t("Approve & send")}</button>)}
              {pending && pending.action_id && (
                <button className="note__btn note__btn--secondary" disabled={busy === r.id}
                  onClick={() => act(r.id, `/actions/${pending.action_id}/skip`, t("Skipped"))}>{t("Skip")}</button>
              )}
              {pending && pending.action_id && !isCall && pending.channel !== "whatsapp" && pending.status === "awaiting_approval" && (
                <button className="note__btn note__btn--secondary" disabled={busy === r.id}
                  onClick={() => setEditing(edit ? null : { id: r.id, text: pending.draft ?? "", said: NOTHING_SAID })}>{edit ? t("Cancel") : pending.draft ? t("Edit") : t("Write your own")}</button>
              )}
              {!pending && r.prepare_step && (
                <button className="note__btn note__btn--primary" disabled={busy === r.id} onClick={() => prepare(r)}
                  title={t("Creates this client's next step now ({step}), with a draft or a call script to approve. Nothing is sent until you approve.", { step: t(plan.find((s) => s.id === r.prepare_step)?.name ?? "") })}>
                  {plan.find((s) => s.id === r.prepare_step)?.action === "call" ? t("Prepare the call") : t("Prepare the message")}</button>
              )}
              <PauseButton id={r.id} paused={r.paused} onDone={reload} />
            </div>}
          </article>
        );
      })}
      {logging && (
        <Modal title={t("How did the call go?")} sub={logging.row.name} onClose={() => setLogging(null)}>
          <label className="field">{t("Note (optional)")}
            <textarea className="input" rows={3} maxLength={500} value={logging.note}
              placeholder={t("For example: call back after 6pm, wants a Saturday")}
              onChange={(e) => setLogging({ ...logging, note: e.target.value })} />
          </label>
          <div style={{ display: "grid", gap: 8, marginTop: 12 }}>
            {CALL_RESULTS.map((o) => (
              <button key={o.key} className="conn__btn" onClick={() => void logCall(o.key)}>{t(o.label)}</button>
            ))}
          </div>
        </Modal>
      )}
    </div>
  );
}

function PauseButton({ id, paused, onDone }: { id: string; paused: boolean; onDone: () => Promise<void> }) {
  const { t } = useT();
  const toast = useToast();
  const toggle = async () => {
    try {
      await post(`/nurture/journeys/${id}/pause`, { paused: !paused });
      toast(paused ? t("Reminders on again") : t("Reminders stopped for this client"));
      await onDone();
    } catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
  };
  return (
    <button className="note__btn note__btn--secondary nurture__pause" onClick={toggle}
      title={paused ? t("Start the reminders again") : t("Stop the reminders for this client")} aria-label={paused ? t("Start the reminders again") : t("Stop the reminders for this client")}>
      <i className={`ti ${paused ? "ti-player-play" : "ti-player-pause"}`} />
    </button>
  );
}

// ---------------------------------------------------------------------------

function Services({ owner, onChange }: { owner: boolean; onChange: () => void }) {
  const { t, mt } = useT();
  const toast = useToast();
  const { data, error, loading, reload } = useApi<{ services: Service[] }>("/nurture/services");
  const [busy, setBusy] = useState(false);
  const save = async (s: Service, body: Record<string, unknown>) => {
    try {
      await api(`/nurture/services/${s.id}`, { method: "PUT", body: JSON.stringify(body) });
      await reload(); onChange();
    } catch (e) { toast(e instanceof Error ? e.message : t("Could not save"), true); }
  };
  const again = async () => {
    setBusy(true);
    try {
      const r = await post<{ updated: number; ai: boolean }>("/nurture/services/suggest");
      toast(r.ai ? t("The AI updated {n} services. Services you changed by hand were kept.", { n: r.updated }) : t("The AI is not available right now. The intervals were not changed."), !r.ai);
      await reload(); onChange();
    } finally { setBusy(false); }
  };
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (loading && !data) return <Loading rows={3} height={48} />;
  const rows = data?.services ?? [];
  if (!rows.length) return <Empty title={t("No services yet")} text={t("Services appear here after your first import.")} />;
  return (
    <>
      <div className="nurture__bar">
        <div className="sub" style={{ margin: 0 }}>{t("How many days until a client should come back after each service. Services in the same group share one reminder. Add-ons never get a reminder of their own.")} {t("When the AI suggests the days, it gets the service names and categories only, never anything about a client.")}</div>
        {owner && <button className="table__btn table__btn--ghost" disabled={busy} onClick={again}><i className="ti ti-sparkles" /> {busy ? t("Asking the AI…") : t("Ask the AI again")}</button>}
      </div>
      <div className="table-wrap">
        <table className="table nurture__table">
          <thead><tr><th>{t("Service")}</th><th>{t("Visits")}</th><th>{t("Group")}</th><th>{t("Come back after")}</th><th>{t("Add-on")}</th><th>{t("On")}</th></tr></thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.id} className={s.enabled ? undefined : "nurture__off"}>
                <td>
                  <div className="table__name nurture__clip" title={s.name}>{s.name}</div>
                  <div className="table__sub nurture__reason">
                    <span className={`nurture__src nurture__src--${s.source}`}>{s.source === "ai" ? t("AI") : s.source === "staff" ? t("Set by you") : t("Rule")}</span> {mt(s.reason)}
                  </div>
                </td>
                <td>{s.visits}</td>
                <td><input className="input nurture__input nurture__input--wide" defaultValue={s.family} disabled={!owner} key={s.family}
                  onBlur={(e) => e.target.value.trim() && e.target.value !== s.family && save(s, { family: e.target.value })} aria-label={t("Group")} /></td>
                <td>
                  {s.is_addon ? <span className="table__sub">{t("No reminder")}</span> : (
                    <div className="nurture__days">
                      <input className="input nurture__input" type="number" min={1} max={730} defaultValue={s.interval_days ?? ""} key={String(s.interval_days)} disabled={!owner}
                        placeholder="–" aria-label={t("Days")}
                        onBlur={(e) => {
                          const v = e.target.value === "" ? null : Number(e.target.value);
                          if (v !== s.interval_days) void save(s, v === null ? { no_reminder: true } : { interval_days: v });
                        }} />
                      <span className="table__sub">{t("days")}</span>
                    </div>
                  )}
                </td>
                <td><input type="checkbox" checked={s.is_addon} disabled={!owner} onChange={(e) => save(s, { is_addon: e.target.checked })} aria-label={t("Add-on")} /></td>
                <td><input type="checkbox" checked={s.enabled} disabled={!owner} onChange={(e) => save(s, { enabled: e.target.checked })} aria-label={t("On")} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

// ---------------------------------------------------------------------------

const DEFAULT_STEPS: WorkflowStep[] = [
  { id: "thanks", name: "Thank-you", anchor: "after_visit", days: 1, action: "message", enabled: true, instructions: "" },
  { id: "reminder", name: "Reminder", anchor: "before_due", days: 7, action: "message", enabled: true, instructions: "" },
  { id: "followup", name: "Follow-up", anchor: "after_due", days: 7, action: "message", enabled: true, instructions: "" },
  { id: "call", name: "Call", anchor: "after_due", days: 21, action: "call", enabled: true, instructions: "" },
];
const ANCHORS: [Anchor, string][] = [["after_visit", T("days after the visit")], ["before_due", T("days before the due date")], ["after_due", T("days after the due date")]];
// Where a step sits in time: after-visit steps first, then the due-date ones in order.
const when = (s: WorkflowStep) => (s.anchor === "after_visit" ? -10000 + s.days : s.anchor === "before_due" ? -s.days : s.days);
type Draft = WorkflowStep & { key: string; shown: string };

function WorkflowEditor({ owner, value, onSaved }: { owner: boolean; value: Workflow; onSaved: () => void }) {
  const { t, ts } = useT();
  const toast = useToast();
  const load = (steps: WorkflowStep[]): Draft[] => [...steps].sort((a, b) => when(a) - when(b))
    .map((s, i) => ({ ...s, key: s.id ?? `new-${i}`, shown: t(s.name) }));
  const [steps, setSteps] = useState<Draft[]>(() => load(value.steps));
  const [limit, setLimit] = useState(value.daily_limit);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSteps(load(value.steps)); setLimit(value.daily_limit); }, [value]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (key: string, patch: Partial<Draft>) => setSteps((all) => all.map((s) => (s.key === key ? { ...s, ...patch } : s)));
  const add = () => {
    const last = Math.max(0, ...steps.filter((s) => s.anchor === "after_due").map((s) => s.days));
    const name = t("New step");
    setSteps([...steps, { key: `new-${Date.now()}`, name, shown: name, anchor: "after_due", days: last + 7, action: "message", enabled: true, instructions: "" }]);
  };
  const save = async () => {
    setBusy(true);
    try {
      // A default name left as shown is saved in English, so it stays translated for everyone.
      const body = { daily_limit: limit,
        steps: steps.map(({ key: _k, shown, ...s }) => ({ ...s, name: shown.trim() === t(s.name) ? s.name : shown.trim() })) };
      await api("/nurture/workflow", { method: "PUT", body: JSON.stringify(body) });
      toast(t("Workflow saved")); onSaved();
    } catch (e) { toast(e instanceof Error ? ts(e.message) : t("Could not save"), true); }
    finally { setBusy(false); }
  };
  const hint = (s: Draft) => s.action === "call" ? t("A call task with a script appears on the client's card here for the front desk.")
    : s.anchor === "after_visit" ? t("A text or email after every visit, not only the first: a thank-you, aftercare advice or a check-in.")
    : s.anchor === "before_due" ? t("Invites the client to book before the treatment is due. The due date is the last visit plus the service's interval.")
    : t("Sent when the client has not booked yet.");

  return (
    <div className="card nurture__workflow">
      <p className="nurture__steptext" style={{ margin: "0 0 20px" }}>{t("Add, remove or change the steps. Each one is prepared as a draft on its day, and nothing goes out until someone approves it.")}</p>
      <div className="how-stages">
        {steps.map((s, i) => (
          <section className={`how-stage${s.enabled ? "" : " nurture__off"}`} key={s.key}>
            <div className="how-stage__num" aria-hidden="true">{i + 1}</div>
            <div className="how-stage__body">
              <div className="nurture__stephead">
                <input className="input nurture__input nurture__input--name" value={s.shown} maxLength={60} disabled={!owner}
                  onChange={(e) => set(s.key, { shown: e.target.value })} aria-label={t("Step name")} />
                <label className="nurture__flag"><input type="checkbox" checked={s.enabled} disabled={!owner} onChange={(e) => set(s.key, { enabled: e.target.checked })} /> {t("On")}</label>
                {owner && <button className="table__btn table__btn--ghost nurture__remove" onClick={() => setSteps(steps.filter((x) => x.key !== s.key))}>{t("Remove")}</button>}
              </div>
              <div className="nurture__when">
                <input className="input nurture__input" type="number" min={0} value={s.days} disabled={!owner}
                  onChange={(e) => set(s.key, { days: Number(e.target.value) })} aria-label={t("Days")} />
                <select className="input nurture__select" value={s.anchor} disabled={!owner} onChange={(e) => set(s.key, { anchor: e.target.value as Anchor })} aria-label={t("When")}>
                  {ANCHORS.map(([k, label]) => <option key={k} value={k}>{t(label)}</option>)}
                </select>
                <select className="input nurture__select" value={s.action} disabled={!owner} onChange={(e) => set(s.key, { action: e.target.value as "message" | "call" })} aria-label={t("Action")}>
                  <option value="message">{t("Send a text or email")}</option>
                  <option value="call">{t("Call from the front desk")}</option>
                </select>
              </div>
              <p className="nurture__steptext" style={{ marginTop: 6 }}>{hint(s)}</p>
              {s.action === "call" && <textarea className="input bv-textarea nurture__instructions" rows={2} maxLength={400} disabled={!owner} value={s.instructions}
                placeholder={t("Optional: what the front desk should cover on the call")}
                onChange={(e) => set(s.key, { instructions: e.target.value })} aria-label={t("Notes for the call")} />}
            </div>
          </section>
        ))}
      </div>
      {owner && (
        <div className="nurture__stepadd">
          <button className="table__btn table__btn--ghost" onClick={add} disabled={steps.length >= 10}>{t("Add a step")}</button>
          <button className="table__btn table__btn--ghost" onClick={() => setSteps(load(DEFAULT_STEPS))}>{t("Restore the default steps")}</button>
        </div>
      )}
      <div className="nurture__rule" style={{ marginTop: 20 }}>
        <i className="ti ti-moon" aria-hidden="true" />
        <div>
          <div className="nurture__ruletitle">{t("When a client leaves the cycle")}</div>
          <p className="nurture__steptext">
            {t("When they count as dormant, the same rule as everywhere in the app: no visit for {n} days (Dormant after, in Settings), or 1.5 times the treatment's interval if that is longer. The last step always gets its chance first. The client then shows in Dormant patients for a win-back.", { n: value.dormant_days })}
            {" "}<Link href="/settings">{t("Change it in Settings")}</Link>
          </p>
        </div>
      </div>
      <div className="nurture__bar" style={{ marginTop: 16 }}>
        <div>
          <div className="nurture__when">{t("At most")} <input className="input nurture__input" type="number" min={1} max={500} value={limit} disabled={!owner} onChange={(e) => setLimit(Number(e.target.value))} aria-label={t("Daily limit")} /> {t("new cards a day.")}</div>
          <p className="nurture__steptext" style={{ marginTop: 8 }}>{t("Spreads the work after a big import. When more clients are due a step on the same day, thank-yous go first, then reminders, follow-ups and calls, earliest due date first; the rest wait for the next day.")}</p>
          <p className="nurture__steptext" style={{ marginTop: 8 }}>{t("A booking stops the steps tied to the due date; a new visit starts a new cycle. Never two messages within 3 days. Clients without consent for texts or emails get the first call step instead of messages.")}</p>
        </div>
        {owner && <button className="table__btn" disabled={busy} onClick={save}>{busy ? t("Saving…") : t("Save workflow")}</button>}
      </div>
    </div>
  );
}
