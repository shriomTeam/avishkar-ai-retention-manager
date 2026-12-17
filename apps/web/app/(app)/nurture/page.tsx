"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { useMe } from "@/components/me";
import { useToast } from "@/components/toast";
import { Crumb, Empty, ErrorState, Loading, Metric, Modal } from "@/components/ui";
import { locale, T, useT } from "@/lib/i18n";

type Step = { step: string; at: string; action_id: string | null; status: string; channel: string | null; draft: string | null; subject: string | null; script?: string | null };
type Row = {
  id: string; patient_id: string; name: string; contact: { sms: boolean; email: boolean; phone: boolean };
  family: string; service: string; last_visit: string; interval_days: number; due_on: string; days_until_due: number;
  next_appt: string | null; stage: string; paused: boolean; steps: Step[]; next_step: string | null;
};
type Workflow = {
  thanks_enabled: boolean; thanks_after_days: number; reminder_days_before: number; followup_enabled: boolean;
  followup_days_after: number; call_enabled: boolean; call_days_after: number; lapse_days_after: number; daily_limit: number;
};
type Page = {
  metrics: { active: number; due_7d: number; overdue: number; rebooked_30d: number; waiting_approval: number; ready_today: number | null };
  counts: Record<string, number>; rows: Row[]; workflow: Workflow;
  last_import: { filename: string; at: string; stats: Record<string, number> } | null;
};
type Service = { id: string; name: string; category: string | null; family: string; interval_days: number | null; is_addon: boolean; enabled: boolean; source: string; reason: string; visits: number };

const STAGE_LABEL: Record<string, string> = {
  thanks: T("Just visited"), waiting: T("Waiting"), due_soon: T("Due soon"), due: T("Due now"), overdue: T("Overdue"),
  lapsed: T("Lapsed"), rebooked: T("Rebooked"), paused: T("Paused"),
};
const STAGE_BADGE: Record<string, string> = { thanks: "growth", due_soon: "watch", due: "high", overdue: "critical", rebooked: "upsell", waiting: "neutral", lapsed: "neutral", paused: "neutral" };
const STEP_LABEL: Record<string, string> = { thanks: T("Thank-you"), reminder: T("Reminder"), followup: T("Follow-up"), call: T("Call") };
const STATUS_LABEL: Record<string, string> = {
  pending_ai: T("Writing draft"), awaiting_approval: T("To approve"), approved: T("Approved"), sent: T("Sent"),
  replied: T("Replied"), done: T("Done"), skipped: T("Skipped"), blocked: T("Not sent"), failed: T("Failed"), withdrawn: T("Withdrawn"), unknown: T("Unknown"),
};
const FILTERS = ["action", "thanks", "due_soon", "due", "overdue", "waiting", "rebooked", "lapsed", "paused", "all"] as const;

const short = (name: string) => (name.length > 28 ? `${name.slice(0, 18)}…${name.slice(-8)}` : name);

function useDate() {
  return (iso: string | null | undefined) => (iso ? new Date(iso + "T12:00:00").toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric" }) : "–");
}

export default function NurturePage() {
  const { t } = useT();
  const me = useMe();
  const owner = me?.user.role === "owner";
  const [tab, setTab] = useState<"clients" | "services" | "workflow">("clients");
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("action");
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
      toast(r.created ? t("{n} steps created. The AI is writing the drafts.", { n: r.created }) : t("No new steps today. Everyone is up to date."));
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
          <div className="sub">{t("Keep every client on their treatment cycle: a thank-you after each visit, a reminder before the next session is due, then a follow-up and a call from the front desk.")}</div>
        </div>
        <div className="nurture__actions">
          {owner && <button className="table__btn table__btn--ghost" onClick={() => setImporting(true)}><i className="ti ti-upload" /> {t("Import client file")}</button>}
          <button className="table__btn" onClick={run} disabled={running || !!empty}>
            <i className="ti ti-sparkles" /> {running ? t("Creating…") : t("Create today's steps")}
          </button>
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
            <p>{t("Export your appointments from your booking software (Planity, Fresha, Zenoti or a spreadsheet) as Excel or CSV. Any columns, in French or English: the AI finds the client, the service and the visit date, and you check it before anything is saved.")}</p>
            {owner ? <button className="table__btn" onClick={() => setImporting(true)}>{t("Import client file")}</button> : <p>{t("Ask the account owner to import it.")}</p>}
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
                  const label = k === "all" ? t("All") : k === "action" ? t("Needs attention") : t(STAGE_LABEL[k]);
                  return <button key={k} className={`chip${filter === k ? " chip--active" : ""}`} onClick={() => setFilter(k)}>{label}{n != null ? ` (${n})` : ""}</button>;
                })}
              </div>
              {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={56} /> : (
                <Journeys rows={data?.rows ?? []} reload={reload} />
              )}
            </>
          )}
          {tab === "services" && <Services owner={owner} onChange={reload} />}
          {tab === "workflow" && data && <WorkflowEditor owner={owner} value={data.workflow} onSaved={reload} />}
        </>
      )}
      {importing && <ImportModal onClose={() => setImporting(false)} onDone={() => { void reload(); }} />}
    </section>
  );
}

// ---------------------------------------------------------------------------

function Journeys({ rows, reload }: { rows: Row[]; reload: () => Promise<void> }) {
  const { t, tn, mt } = useT();
  const fmt = useDate();
  const toast = useToast();
  const [open, setOpen] = useState<string | null>(null);
  if (rows.length === 0) return <Empty title={t("Nobody here")} text={t("Clients move between these lists as their next session comes due.")} />;

  const act = async (path: string, ok: string) => {
    try { await post(path); toast(ok); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
  };
  const due = (r: Row) => r.days_until_due > 0 ? tn(r.days_until_due, "in {n} day", "in {n} days")
    : r.days_until_due === 0 ? t("today") : tn(-r.days_until_due, "{n} day late", "{n} days late");

  return (
    <div className="table-wrap">
      <table className="table nurture__table">
        <thead><tr><th>{t("Client")}</th><th>{t("Treatment")}</th><th>{t("Next session due")}</th><th>{t("Stage")}</th><th>{t("Steps")}</th><th></th></tr></thead>
        <tbody>
          {rows.map((r) => {
            const latest = r.steps[r.steps.length - 1];
            const pending = r.steps.find((s) => s.status === "awaiting_approval");
            return [
              <tr key={r.id}>
                <td>
                  <div className="table__name">{r.name}</div>
                  <div className="table__sub nurture__contact">
                    <i className={`ti ti-message${r.contact.sms ? "" : "-off"}`} title={r.contact.sms ? t("Can receive texts") : t("No text consent or number")} />
                    <i className={`ti ti-mail${r.contact.email ? "" : "-off"}`} title={r.contact.email ? t("Can receive emails") : t("No email consent or address")} />
                    <i className={`ti ti-phone${r.contact.phone ? "" : "-off"}`} title={r.contact.phone ? t("Has a phone number") : t("No phone number")} />
                  </div>
                </td>
                <td><div className="table__name nurture__clip" title={r.family}>{r.family}</div><div className="table__sub nurture__clip" title={r.service}>{r.service} · {t("every {n} days", { n: r.interval_days })}</div></td>
                <td><div>{fmt(r.due_on)}</div><div className="table__sub">{r.next_appt ? t("Booked for {date}", { date: fmt(r.next_appt) }) : due(r)}</div>
                  <div className="table__sub">{t("Last visit {date}", { date: fmt(r.last_visit) })}</div></td>
                <td><span className={`nurture__stage nurture__stage--${STAGE_BADGE[r.stage] ?? "neutral"}`}>{t(STAGE_LABEL[r.stage] ?? r.stage)}</span></td>
                <td>
                  <div className="nurture__steps">
                    {(["thanks", "reminder", "followup", "call"] as const).map((k) => {
                      const s = r.steps.find((x) => x.step === k);
                      const cls = !s ? "" : s.status === "skipped" ? " nurture__dot--skip" : ["sent", "done", "replied", "approved"].includes(s.status) ? " nurture__dot--done" : " nurture__dot--open";
                      return <span key={k} className={`nurture__dot${cls}`} title={`${t(STEP_LABEL[k])}${s ? ` · ${t(STATUS_LABEL[s.status] ?? s.status)} · ${fmt(s.at)}` : ""}`} />;
                    })}
                  </div>
                  <div className="table__sub nurture__nowrap">
                    {latest ? `${t(STEP_LABEL[latest.step])} · ${t(STATUS_LABEL[latest.status] ?? latest.status)}` : r.next_step ? t("Next: {step}", { step: t(STEP_LABEL[r.next_step]) }) : "–"}
                  </div>
                </td>
                <td className="nurture__rowbtns">
                  {pending && <button className="table__btn" onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? t("Close") : t("Review")}</button>}
                  <PauseButton id={r.id} paused={r.paused} onDone={reload} />
                </td>
              </tr>,
              open === r.id && pending ? (
                <tr key={r.id + "-draft"} className="nurture__draftrow">
                  <td colSpan={6}>
                    <div className="nurture__draft">
                      <div className="note__preview-label">{pending.channel === "call" ? t("Call script") : `${t(STEP_LABEL[pending.step])} · ${pending.channel === "email" ? t("Email") : t("Text message")}`}</div>
                      {pending.subject && pending.channel !== "call" && <div className="nurture__subject">{mt(pending.subject)}</div>}
                      <div className="nurture__body">{mt(pending.channel === "call" ? pending.script || pending.draft : pending.draft) || t("Draft is being written...")}</div>
                      <div className="nurture__draftbtns">
                        {pending.channel === "call"
                          ? <button className="table__btn" onClick={() => act(`/actions/${pending.action_id}/called`, t("Marked as called"))}>{t("Mark as called")}</button>
                          : <button className="table__btn" disabled={!pending.draft} onClick={() => act(`/actions/${pending.action_id}/approve`, t("Approved. It will be sent within the sending rules."))}>{t("Approve & send")}</button>}
                        <button className="table__btn table__btn--ghost" onClick={() => act(`/actions/${pending.action_id}/skip`, t("Skipped"))}>{t("Skip")}</button>
                        <Link className="table__btn table__btn--ghost" href="/">{t("Edit in Today")}</Link>
                      </div>
                    </div>
                  </td>
                </tr>
              ) : null,
            ];
          })}
        </tbody>
      </table>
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
    <button className="table__btn table__btn--ghost nurture__icon" onClick={toggle}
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
        <div className="sub" style={{ margin: 0 }}>{t("How many days until a client should come back after each service. Services in the same group share one reminder. Add-ons never get a reminder of their own.")}</div>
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

function WorkflowEditor({ owner, value, onSaved }: { owner: boolean; value: Workflow; onSaved: () => void }) {
  const { t } = useT();
  const toast = useToast();
  const [w, setW] = useState<Workflow>(value);
  const [busy, setBusy] = useState(false);
  useEffect(() => setW(value), [value]);
  const num = (k: keyof Workflow) => (
    <input className="input nurture__input" type="number" value={Number(w[k])} disabled={!owner}
      onChange={(e) => setW({ ...w, [k]: Number(e.target.value) })} aria-label={k} />
  );
  const flag = (k: keyof Workflow) => (
    <label className="nurture__flag"><input type="checkbox" checked={Boolean(w[k])} disabled={!owner} onChange={(e) => setW({ ...w, [k]: e.target.checked })} /> {t("On")}</label>
  );
  const save = async () => {
    setBusy(true);
    try { await api("/nurture/workflow", { method: "PUT", body: JSON.stringify(w) }); toast(t("Workflow saved")); onSaved(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Could not save"), true); }
    finally { setBusy(false); }
  };
  const stage = (n: number, when: React.ReactNode, title: string, text: string, extra?: React.ReactNode) => (
    <section className="how-stage">
      <div className="how-stage__num" aria-hidden="true">{n}</div>
      <div className="how-stage__body">
        <div className="how-stage__when nurture__when">{when}</div>
        <h4 className="how-stage__title">{title}</h4>
        <p className="nurture__steptext">{text}</p>
        {extra}
      </div>
    </section>
  );
  return (
    <div className="card nurture__workflow">
      <div className="how-stages">
        {stage(1, <>{num("thanks_after_days")} {t("days after the visit")} {flag("thanks_enabled")}</>, t("Thank-you"),
          t("Thanks the client on behalf of the clinic after every visit, not only the first, and says when the next session is best."))}
        {stage(2, <>{num("reminder_days_before")} {t("days before the due date")}</>, t("Treatment due reminder"),
          t("The due date is the last visit plus the service's interval. The message invites the client to book the next session."))}
        {stage(3, <>{num("followup_days_after")} {t("days after the due date")} {flag("followup_enabled")}</>, t("Follow-up"),
          t("A short second note when the client has not booked. Never two messages within 3 days."))}
        {stage(4, <>{num("call_days_after")} {t("days after the due date")} {flag("call_enabled")}</>, t("Call from the front desk"),
          t("A call task with a script appears in Today. Clients without consent for texts or emails get this call instead of the messages."))}
        {stage(5, <>{num("lapse_days_after")} {t("days after the due date")}</>, t("Lapsed"),
          t("The cycle stops. The client shows in Dormant patients for a win-back."))}
      </div>
      <div className="nurture__bar" style={{ marginTop: 8 }}>
        <div>
          <div className="nurture__when">{t("At most")} {num("daily_limit")} {t("new steps a day.")}</div>
          <p className="nurture__steptext" style={{ marginTop: 8 }}>{t("A booking stops the reminders; a new visit starts a new cycle. Every message waits for approval.")}</p>
        </div>
        {owner && <button className="table__btn" disabled={busy} onClick={save}>{busy ? t("Saving…") : t("Save workflow")}</button>}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------

type Preview = {
  sheet: string; sheets: { name: string; rows: number; score: number }[]; header_row: number; headers: string[];
  samples: string[][]; rows: number; mapping: Record<string, string | null>; mapping_source: "saved" | "ai" | "rules";
  fields: { key: string; label: string; group: string; required?: boolean }[]; missing: string[]; date_order: string;
};
type Result = { stats: Record<string, number>; skipped: string[] };

const FIELD_HELP: Record<string, string> = {
  full_name: T("Client name"), first_name: T("First name"), last_name: T("Last name"), email: T("Email"), phone: T("Phone"),
  client_id: T("Client ID"), service: T("Service"), category: T("Service category"), visit_date: T("Visit date"),
  visit_time: T("Visit time"), status: T("Attended / status"), price: T("Price"), provider: T("Staff member"),
  booked_date: T("Booked on"), sms_opt_in: T("SMS consent"), email_opt_in: T("Email consent"),
};
const GROUPS: [string, string][] = [["client", T("Client")], ["visit", T("Visit")], ["consent", T("Consent")]];

function ImportModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string | null>>({});
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);

  const load = async (f: File, sheet?: string) => {
    setBusy(true); setErr(null);
    const fd = new FormData();
    fd.append("file", f);
    if (sheet) fd.append("sheet", sheet);
    try { const p = await api<Preview>("/nurture/preview", { method: "POST", body: fd }); setPreview(p); setMapping(p.mapping); }
    catch (x) { setErr(x instanceof Error ? x.message : t("Upload failed")); setPreview(null); }
    finally { setBusy(false); }
  };
  const submit = async () => {
    if (!file || !preview) return;
    setBusy(true); setErr(null);
    const fd = new FormData();
    fd.append("file", file); fd.append("sheet", preview.sheet); fd.append("mapping", JSON.stringify(mapping)); fd.append("consent", String(consent));
    try { setResult(await api<Result>("/nurture/import", { method: "POST", body: fd })); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : t("Import failed")); }
    finally { setBusy(false); }
  };
  const col = (h: string | null) => (preview && h ? preview.headers.indexOf(h) : -1);
  const sample = (h: string | null) => {
    const i = col(h);
    return i < 0 || !preview ? "" : preview.samples.map((r) => r[i]).filter(Boolean).slice(0, 2).join(" · ");
  };
  const contact = ["full_name", "first_name", "last_name", "email", "phone", "client_id"].some((k) => mapping[k]);
  const ready = contact && mapping.service && mapping.visit_date;

  return (
    <Modal title={t("Import client file")} sub={t("Excel (.xlsx) or CSV. Any layout, in French or English.")} onClose={onClose}>
      {result ? (
        <div aria-live="polite">
          <div className="nurture__result">
            <Metric label={t("Clients")} value={String(result.stats.clients)} />
            <Metric label={t("Visits")} value={String(result.stats.visits)} />
            <Metric label={t("New services")} value={String(result.stats.new_services)} />
            <Metric label={t("Clients in a cycle")} value={String(result.stats.journeys)} />
          </div>
          {result.stats.skipped > 0 && (
            <details className="nurture__skipped"><summary>{t("{n} rows skipped", { n: result.stats.skipped })}</summary>
              <ul>{result.skipped.map((s) => <li key={s}>{s}</li>)}</ul></details>
          )}
          <p className="table__sub">{t("Check the intervals in Services & intervals, then press Create today's steps.")}</p>
          <div className="modal__actions"><button className="table__btn" onClick={onClose}>{t("Done")}</button></div>
        </div>
      ) : (
        <>
          <label className="field">{t("File")}
            <input className="input" type="file" accept=".xlsx,.xlsm,.csv,.tsv,.txt,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); setResult(null); if (f) void load(f); }} />
          </label>
          {busy && !preview && <div className="table__sub" role="status">{t("Reading the file…")}</div>}
          {preview && (
            <>
              {preview.sheets.length > 1 && (
                <label className="field">{t("Sheet")}
                  <select className="input" value={preview.sheet} onChange={(e) => file && load(file, e.target.value)}>
                    {preview.sheets.map((s) => <option key={s.name} value={s.name}>{s.name} ({t("{n} rows", { n: s.rows })})</option>)}
                  </select>
                </label>
              )}
              <div className={`nurture__source nurture__source--${preview.mapping_source}`}>
                <i className={`ti ${preview.mapping_source === "ai" ? "ti-sparkles" : preview.mapping_source === "saved" ? "ti-history" : "ti-columns"}`} />{" "}
                {preview.mapping_source === "ai" ? t("The AI matched the columns. Check them below.")
                  : preview.mapping_source === "saved" ? t("Same columns as your last import: the same choices are used.")
                  : t("Columns matched by their names. Check them below.")}
                {" "}{t("{n} rows in '{sheet}'.", { n: preview.rows, sheet: preview.sheet })}
              </div>
              <div className="nurture__map">
                {GROUPS.map(([g, label]) => (
                  <div key={g} className="nurture__mapgroup">
                    <div className="nurture__maptitle">{t(label)}</div>
                    {preview.fields.filter((f) => f.group === g).map((f) => (
                      <label key={f.key} className="nurture__maprow">
                        <span>{t(FIELD_HELP[f.key] ?? f.label)}{f.required ? " *" : ""}</span>
                        <select className="input" value={mapping[f.key] ?? ""} onChange={(e) => setMapping({ ...mapping, [f.key]: e.target.value || null })}>
                          <option value="">{t("— not in the file —")}</option>
                          {preview.headers.map((h) => <option key={h} value={h}>{h}</option>)}
                        </select>
                        <span className="table__sub nurture__clip" title={sample(mapping[f.key])}>{sample(mapping[f.key])}</span>
                      </label>
                    ))}
                  </div>
                ))}
              </div>
              {!contact && <div className="form-error">{t("Choose at least one of: client name, email or phone.")}</div>}
              {!mapping.sms_opt_in && !mapping.email_opt_in && (
                <label className="nurture__consent">
                  <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                  <span>{t("These clients agreed to receive messages from the clinic (for example the reminder box in the booking software, or the client file opt-in). Without this, new clients get a call from the front desk instead of texts and emails.")}</span>
                </label>
              )}
            </>
          )}
          {err && <div className="form-error" role="alert">{err}</div>}
          <div className="modal__actions">
            <button className="table__btn table__btn--ghost" onClick={onClose}>{t("Cancel")}</button>
            <button className="table__btn" disabled={busy || !ready} onClick={submit}>{busy && preview ? t("Importing…") : t("Import")}</button>
          </div>
        </>
      )}
    </Modal>
  );
}
