"use client";
import Link from "next/link";
import { useState } from "react";
import { ago, post, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Empty, ErrorState, Loading, Modal } from "@/components/ui";

type Status = "in_review" | "approved" | "rejected" | "retired";
type Channel = "sms" | "email";
type Language = "fr" | "en";
type Template = {
  id: string; version: number; variant: string; purpose: string; channel: Channel; language: Language; level: number; segment_key: string;
  subject: string | null; body: string; required_slots: string[]; tags: string[]; status: Status; source: string;
  created_by: string; created_at: string; reviewed_by: string | null; reviewed_at: string | null; reject_reason: string | null; sent: number;
};
type Pool = { templates: Template[]; counts: Record<Status, number>; waiting_cards: number; ai_on: boolean };
type Slots = { approved: number; in_review: number };
type Segment = { language: Language; level: number; segment_key: string; patients: number; wanted: number; sms: Slots; email: Slots };
type Job = { id: string; level: number; segment_key: string; prompt: Record<string, unknown>; model: string; status: string; kept: number; dropped: { subject: string | null; body: string; reasons: string[] }[]; created_by: string; created_at: string };
type Coverage = { rows: Segment[]; own_templates_from: number; jobs: Job[] };
type Target = { purpose: string; channel: Channel; language: Language; level: number; segment_key: string };

const STATUSES: { key: Status; label: string }[] = [
  { key: "in_review", label: "To review" }, { key: "approved", label: "Approved" }, { key: "rejected", label: "Rejected" }, { key: "retired", label: "Retired" },
];
const PURPOSES = [
  { key: "reactivation", label: "Win-back" }, { key: "thanks", label: "Thank-you after a visit" }, { key: "reminder", label: "Treatment due" },
  { key: "followup", label: "Follow-up, not booked yet" }, { key: "review", label: "Review request" }, { key: "package", label: "Package ending" },
];
const CATEGORIES = ["injectables", "skin", "body", "laser", "hair", "beauty", "wellness", "medical", "other"];
const TIERS: Record<string, string> = { t1: "1 visit", t2: "2 to 4 visits", t3: "5 or more visits" };
const SLOTS = "{first_name} {clinic_name} {injector_name} {treatment_name} {time_since_visit} {booking_link} {review_link}";
const LANG: Record<Language, string> = { fr: "French", en: "English" };
const CHANNEL: Record<Channel, string> = { sms: "Text", email: "Email" };

const purposeLabel = (key: string) => PURPOSES.find((p) => p.key === key)?.label ?? key;
const words = (code: string) => { const s = code.replace(/_/g, " "); return s[0].toUpperCase() + s.slice(1); };
const sent = (v: unknown) => (v === null ? "not given" : Array.isArray(v) ? v.join(", ") || "none" : v === true ? "yes" : v === false ? "no" : String(v));
/** "facial|6-9m|t2" as a person would say it. */
function segmentLabel(key: string) {
  if (key === "universal") return "Any patient";
  return key.split("|").map((p) => TIERS[p] ?? (p === "injector" ? "injector on record" : p === "12m+" ? "over 12 months ago"
    : /^\d+-\d+m$/.test(p) ? `${p.slice(0, -1).replace("-", " to ")} months ago` : words(p))).join(" · ");
}

export default function TemplatesPage() {
  const { data: me, error: meError } = useApi<{ email: string }>("/admin/me");
  const [status, setStatus] = useState<Status>("in_review");
  const [purpose, setPurpose] = useState("reactivation");
  const pool = useApi<Pool>(me ? `/admin/templates?status=${status}` : null);
  const coverage = useApi<Coverage>(me ? `/admin/templates/coverage?purpose=${purpose}` : null);
  const [busy, setBusy] = useState<string | null>(null);
  const [editing, setEditing] = useState<Template | null>(null);
  const [rejecting, setRejecting] = useState<Template | null>(null);
  const [retiring, setRetiring] = useState<Template | null>(null);
  const [writing, setWriting] = useState<Target | null>(null);
  const [generating, setGenerating] = useState<Target | null>(null);
  const toast = useToast();

  const refresh = async () => { await Promise.all([pool.reload(), coverage.reload()]); };
  const run = async <R,>(key: string, path: string, body: object | undefined, ok: (r: R) => string | { failed: string }) => {
    setBusy(key);
    try {
      const said = ok(await post<R>(path, body));
      if (typeof said === "string") toast(said); else toast(said.failed, true);
      await refresh();
      return typeof said === "string";
    }
    catch (e) { toast(e instanceof Error ? e.message : "Something went wrong", true); return false; }
    finally { setBusy(null); }
  };
  const cards = (n: number) => (n ? ` ${n} waiting ${n === 1 ? "card is" : "cards are"} being filled in.` : "");

  if (meError) return <div className="login"><div className="login__card"><div className="state state--error">{meError}</div></div></div>;
  if (!me) return <div className="login" aria-busy="true"><div className="skeleton" style={{ width: 220, height: 24 }} /></div>;

  const d = pool.data;
  return (
    <>
      <div className="topbar" style={{ display: "flex", justifyContent: "space-between" }}>
        <div className="brand" style={{ padding: 0 }}><div className="brand__mark">∞</div><div className="brand__name">avishkar · platform admin</div></div>
        <Link className="conn__btn" href="/admin" style={{ textDecoration: "none" }}>Clinics</Link>
      </div>
      <main className="main">
        <section className="page page--active" style={{ margin: "0 auto" }}>
          <h1 className="h1">Message templates</h1>
          <div className="sub">Every message a clinic can send starts here. Only approved templates are used, and our system fills in the patient details. Clinics never see this page.</div>
          <div className="sec-note" style={{ marginBottom: 20 }}>
            <i className="ti ti-shield-check" aria-hidden="true" />
            <span><strong>No patient data goes to the AI.</strong> It is asked for texts for a category only, and every prompt is kept below.{" "}
              {d && !d.ai_on && "The AI is off here, so you can add starters or write templates by hand."}</span>
          </div>

          <div className="tpl__bar">
            <div className="chips" style={{ marginBottom: 0 }}>
              {STATUSES.map((s) => (
                <button key={s.key} className={`chip${status === s.key ? " chip--active" : ""}`} aria-pressed={status === s.key} onClick={() => setStatus(s.key)}>
                  {s.label} {d ? d.counts[s.key] ?? 0 : ""}</button>
              ))}
            </div>
            <div className="tpl__tools">
              <button className="conn__btn" disabled={!!busy} onClick={() => run<{ added: number }>("starters", "/admin/templates/starters", undefined,
                (r) => (r.added ? `${r.added} starter templates added. Read and approve them.` : "All starter templates are already here."))}>Add starter templates</button>
              <button className="conn__btn conn__btn--primary" onClick={() => setWriting({ purpose, channel: "sms", language: "fr", level: 5, segment_key: "universal" })}>Write a template</button>
            </div>
          </div>
          {!!d?.waiting_cards && (
            <p className="tpl__waiting" role="status">{d.waiting_cards} patient {d.waiting_cards === 1 ? "card has" : "cards have"} no message because no approved template fits. They fill in as you approve.</p>
          )}

          {pool.error ? <ErrorState message={pool.error} onRetry={pool.reload} /> : !d ? <Loading rows={4} height={200} /> : d.templates.length === 0 ? (
            <Empty title={status === "in_review" ? "Nothing to review" : "Nothing here"}
              text={status === "in_review" && !d.counts.approved ? "The pool is empty. Add the starter templates to begin." : undefined} />
          ) : (
            <div className="notes">
              {d.templates.map((x) => (
                <article key={x.id} className="note tpl">
                  <div className="note__name">{purposeLabel(x.purpose)}</div>
                  <div className="note__context">{LANG[x.language]} · {CHANNEL[x.channel]} · {segmentLabel(x.segment_key)}</div>
                  <div className="note__preview" style={{ marginTop: 12 }}>
                    {x.subject && <div className="note__subject">Subject: {x.subject}</div>}
                    <div className="tpl__body">{x.body}</div>
                  </div>
                  <div className="note__context">
                    {x.source === "ai" ? "Drafted by AI" : x.source === "starter" ? "Starter" : "Written by hand"} · {x.created_by} · {ago(x.created_at)}
                    {x.version > 1 && ` · version ${x.version}`}
                  </div>
                  {x.reviewed_by && x.status !== "in_review" && <div className="note__context">Reviewed by {x.reviewed_by} · sent {x.sent} {x.sent === 1 ? "time" : "times"}</div>}
                  {x.reject_reason && <div className="note__context">Reason: {x.reject_reason}</div>}
                  <div className="note__buttons" style={{ marginTop: 12 }}>
                    {x.status === "in_review" && <>
                      <button className="note__btn note__btn--primary" disabled={!!busy}
                        onClick={() => run<{ cards_written_again: number }>(x.id, `/admin/templates/${x.id}/approve`, undefined, (r) => `Approved.${cards(r.cards_written_again)}`)}>
                        {busy === x.id ? "Approving…" : "Approve"}</button>
                      <button className="note__btn note__btn--secondary" disabled={!!busy} onClick={() => setEditing(x)}>Edit</button>
                      <button className="note__btn note__btn--secondary" disabled={!!busy} onClick={() => setRejecting(x)}>Reject</button>
                    </>}
                    {x.status === "approved" && <>
                      <button className="note__btn note__btn--secondary" disabled={!!busy} onClick={() => setEditing(x)}>Edit</button>
                      <button className="note__btn note__btn--secondary" disabled={!!busy} onClick={() => setRetiring(x)}>Retire</button>
                    </>}
                  </div>
                </article>
              ))}
            </div>
          )}

          <h2 className="h3" style={{ marginTop: 40 }}>Which patients have a message</h2>
          <p className="sub">Groups that exist in the clinics today. A group gets its own templates from {coverage.data?.own_templates_from ?? "…"} patients; smaller groups use the wider one.</p>
          <div className="tpl__bar">
            <label className="tpl__pick">For <select className="input" value={purpose} onChange={(e) => setPurpose(e.target.value)}>
              {PURPOSES.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}</select></label>
          </div>
          {coverage.error ? <ErrorState message={coverage.error} onRetry={coverage.reload} /> : !coverage.data ? <Loading rows={2} height={56} /> : coverage.data.rows.length === 0 ? (
            <Empty title="No patients yet" text="Groups appear once a clinic has patients." />
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Group</th><th>Language</th><th>Patients</th><th>Texts</th><th>Emails</th><th></th></tr></thead>
                <tbody>
                  {coverage.data.rows.map((r) => {
                    const target = (channel: Channel): Target => ({ purpose, channel, language: r.language, level: r.level, segment_key: r.segment_key });
                    return (
                      <tr key={`${r.language}:${r.segment_key}`}>
                        <td><div className="table__name">{segmentLabel(r.segment_key)}</div></td>
                        <td>{LANG[r.language]}</td>
                        <td>{r.patients.toLocaleString()}</td>
                        {(["sms", "email"] as const).map((ch) => (
                          <td key={ch}>{r[ch].approved} of {r.wanted}{r[ch].in_review > 0 && <div className="table__sub">{r[ch].in_review} to review</div>}</td>
                        ))}
                        <td><div className="tpl__rowbtns">
                          <button className="table__btn table__btn--ghost" onClick={() => setWriting(target("sms"))}>Write</button>
                          {d?.ai_on && <button className="table__btn table__btn--ghost" onClick={() => setGenerating(target("sms"))}>Draft with AI</button>}
                        </div></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {!!coverage.data?.jobs.length && <>
            <h2 className="h3" style={{ marginTop: 40 }}>What the AI was asked</h2>
            {coverage.data.jobs.map((j) => (
                <details key={j.id} className="card tpl__job">
                  <summary>{segmentLabel(j.segment_key)} · {j.status === "failed" ? "the AI did not answer" : `${j.kept} kept, ${j.dropped.length} dropped`} · {ago(j.created_at)}</summary>
                  <div className="table__sub" style={{ marginTop: 12 }}>Asked by {j.created_by} · {j.model}</div>
                  <div className="table__sub">Everything it was told, apart from the fixed writing rules:</div>
                  <pre className="tpl__prompt">{Object.entries(j.prompt).map(([k, v]) => `${words(k)}: ${sent(v)}`).join("\n")}</pre>
                  {j.dropped.length > 0 && <ul>{j.dropped.map((x, i) => <li key={i}>Dropped, {x.reasons.join(", ")}: {x.body}</li>)}</ul>}
                </details>
            ))}
          </>}
        </section>
      </main>

      {editing && <TextModal title="Edit template" note={editing.status === "approved" ? "The approved text stays in use until you approve the new version." : "Saved as a new version for review."}
        channel={editing.channel} subject={editing.subject ?? ""} body={editing.body} onClose={() => setEditing(null)}
        onSave={async (subject, body) => {
          if (await run(editing.id, `/admin/templates/${editing.id}/edit`, { subject, body }, () => "Saved. It is under To review.")) { setEditing(null); setStatus("in_review"); }
        }} />}
      {writing && <TargetModal title="Write a template" target={writing} onClose={() => setWriting(null)}
        onSave={async (target, subject, body) => {
          if (await run("create", "/admin/templates", { ...target, subject, body }, () => "Saved. It is under To review.")) { setWriting(null); setStatus("in_review"); }
        }} />}
      {generating && <GenerateModal target={generating} busy={busy === "generate"} onClose={() => setGenerating(null)}
        onRun={async (target, booking_link) => {
          if (await run<Job>("generate", "/admin/templates/generate", { ...target, booking_link }, (j) => j.status === "failed"
            ? { failed: "The AI did not answer. Try again later, or write the template by hand." }
            : `${j.kept} new ${j.kept === 1 ? "draft" : "drafts"} to review.${j.dropped.length ? ` ${j.dropped.length} dropped by our checks.` : ""}`)) { setGenerating(null); setStatus("in_review"); }
        }} />}
      {rejecting && <RejectModal onClose={() => setRejecting(null)} onReject={async (reason) => {
        if (await run(rejecting.id, `/admin/templates/${rejecting.id}/reject`, { reason }, () => "Rejected")) setRejecting(null);
      }} />}
      {retiring && (
        <Modal title="Retire this template?" sub="It is not used again. Cards that hold it, and are not sent yet, get another message." onClose={() => setRetiring(null)}>
          <div className="modal__actions">
            <button className="conn__btn" onClick={() => setRetiring(null)}>Cancel</button>
            <button className="conn__btn conn__btn--primary" disabled={!!busy} onClick={async () => {
              if (await run<{ cards_written_again: number }>(retiring.id, `/admin/templates/${retiring.id}/retire`, undefined, (r) => `Retired.${cards(r.cards_written_again)}`)) setRetiring(null);
            }}>Retire</button>
          </div>
        </Modal>
      )}
    </>
  );
}

function TextFields({ channel, subject, setSubject, body, setBody }: { channel: Channel; subject: string; setSubject: (v: string) => void; body: string; setBody: (v: string) => void }) {
  return (
    <>
      {channel === "email" && <label className="field">Subject<input className="input" maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} /></label>}
      <label className="field">Message
        <textarea className="input tpl__text" rows={channel === "email" ? 8 : 5} maxLength={2000} value={body} onChange={(e) => setBody(e.target.value)} /></label>
      <p className="table__sub">Our system fills in: <code>{SLOTS}</code>. The opt-out line is added by itself. No prices, results or medicine names.</p>
    </>
  );
}

function TextModal({ title, note, channel, subject: s0, body: b0, onClose, onSave }: {
  title: string; note: string; channel: Channel; subject: string; body: string; onClose: () => void; onSave: (subject: string | null, body: string) => Promise<void>;
}) {
  const [subject, setSubject] = useState(s0);
  const [body, setBody] = useState(b0);
  const [saving, setSaving] = useState(false);
  return (
    <Modal title={title} sub={note} onClose={onClose}>
      <TextFields channel={channel} subject={subject} setSubject={setSubject} body={body} setBody={setBody} />
      <div className="modal__actions">
        <button className="conn__btn" onClick={onClose}>Cancel</button>
        <button className="conn__btn conn__btn--primary" disabled={saving || !body.trim() || (body === b0 && subject === s0)}
          onClick={async () => { setSaving(true); await onSave(channel === "email" ? subject : null, body); setSaving(false); }}>{saving ? "Saving…" : "Save for review"}</button>
      </div>
    </Modal>
  );
}

/** Purpose, channel and language, plus the group: fixed when it comes from the table, else everyone or one category. */
function TargetFields({ value: v, set, fixed }: { value: Target; set: (t: Target) => void; fixed: boolean }) {
  return (
    <div className="tpl__grid">
      <label className="field">For<select className="input" value={v.purpose} onChange={(e) => set({ ...v, purpose: e.target.value })}>
        {PURPOSES.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}</select></label>
      <label className="field">Sent as<select className="input" value={v.channel} onChange={(e) => set({ ...v, channel: e.target.value as Channel })}>
        <option value="sms">Text</option><option value="email">Email</option></select></label>
      <label className="field">Language<select className="input" value={v.language} onChange={(e) => set({ ...v, language: e.target.value as Language })}>
        <option value="fr">French</option><option value="en">English</option></select></label>
      <label className="field">Patients{fixed ? <input className="input" value={segmentLabel(v.segment_key)} disabled /> : (
        <select className="input" value={v.segment_key} onChange={(e) => set({ ...v, segment_key: e.target.value, level: e.target.value === "universal" ? 5 : 4 })}>
          <option value="universal">Any patient</option>{CATEGORIES.map((c) => <option key={c} value={c}>{words(c)}</option>)}</select>)}</label>
    </div>
  );
}

function TargetModal({ title, target, onClose, onSave }: { title: string; target: Target; onClose: () => void; onSave: (t: Target, subject: string | null, body: string) => Promise<void> }) {
  const [v, setV] = useState(target);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [saving, setSaving] = useState(false);
  return (
    <Modal title={title} sub="It goes to review first, like every template." onClose={onClose}>
      <TargetFields value={v} set={setV} fixed={target.level < 4} />
      <TextFields channel={v.channel} subject={subject} setSubject={setSubject} body={body} setBody={setBody} />
      <div className="modal__actions">
        <button className="conn__btn" onClick={onClose}>Cancel</button>
        <button className="conn__btn conn__btn--primary" disabled={saving || !body.trim() || (v.channel === "email" && !subject.trim())}
          onClick={async () => { setSaving(true); await onSave(v, v.channel === "email" ? subject : null, body); setSaving(false); }}>{saving ? "Saving…" : "Save for review"}</button>
      </div>
    </Modal>
  );
}

function GenerateModal({ target, busy, onClose, onRun }: { target: Target; busy: boolean; onClose: () => void; onRun: (t: Target, bookingLink: boolean) => Promise<void> }) {
  const [v, setV] = useState(target);
  const [link, setLink] = useState(false);
  return (
    <Modal title="Draft with AI" sub="The AI gets the choices below and nothing about any patient or clinic. Its drafts wait for your review." onClose={() => !busy && onClose()}>
      <TargetFields value={v} set={setV} fixed={target.level < 4} />
      <label className="nurture__flag" style={{ marginTop: 12 }}><input type="checkbox" checked={link} onChange={(e) => setLink(e.target.checked)} /> Leave a place for the booking link</label>
      <div className="modal__actions">
        <button className="conn__btn" disabled={busy} onClick={onClose}>Cancel</button>
        <button className="conn__btn conn__btn--primary" disabled={busy} onClick={() => void onRun(v, link)}>{busy ? "Writing drafts…" : "Write drafts"}</button>
      </div>
    </Modal>
  );
}

function RejectModal({ onClose, onReject }: { onClose: () => void; onReject: (reason: string) => Promise<void> }) {
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  return (
    <Modal title="Reject this template?" sub="It is never used. The reason is kept with it." onClose={onClose}>
      <label className="field">Reason<textarea className="input" rows={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      <div className="modal__actions">
        <button className="conn__btn" onClick={onClose}>Cancel</button>
        <button className="conn__btn conn__btn--primary" disabled={saving || !reason.trim()} onClick={async () => { setSaving(true); await onReject(reason); setSaving(false); }}>Reject</button>
      </div>
    </Modal>
  );
}
