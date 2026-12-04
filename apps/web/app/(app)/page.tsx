"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { post, useApi, money } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Chips, Crumb, Empty, ErrorState, Loading, Modal } from "@/components/ui";

type Card = {
  id: string; patient: { id: string; name: string }; context: string; variant: string;
  badge: { label: string; type: string }; action: string; channel: "sms" | "email" | "call" | "in_person"; status: string;
  preview: { type: "message" | "context"; label?: string; text: string };
  subject: string | null; call_script: string | null; primary_label: string; secondary_label: string;
  ready: boolean; ai_fallback: boolean; edited: boolean; block_reason: string | null;
  channels: { key: "sms" | "email" | "call"; label: string; available: boolean; reason: string | null }[];
  selected: string[];
  previews: { channel: "sms" | "email" | "call"; label: string; text: string; subject?: string | null; script?: string | null }[];
};
type Today = {
  heading: string; sub: string; counts: { today: number; awaiting: number; sent: number; done: number };
  cards: Card[]; footer: { completed_today: number; bookings_revenue: number };
  bulk: { total: number; sms: number; email: number; both: number; email_problem: string | null };
};
type BulkResult = { sent: number; messages: number; skipped: { reason: string; count: number }[] };
type BulkAsk = { channel: "sms" | "email" | "both"; ids: string[] | null; reach: number; total: number };
const WORD = { sms: ["text", "texts"], email: ["email", "emails"], both: ["text + email", "texts + emails"] } as const;
type View = "today" | "awaiting" | "sent" | "done";

export default function TodayPage() {
  const [view, setView] = useState<View>("today");
  const { data, error, loading, reload } = useApi<Today>(`/today?view=${view}`);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const toast = useToast();

  const run = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); toast(ok); setSelected(new Set()); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : "Something went wrong", true); await reload(); }
  };
  const bulk = () => run(() => post("/actions/approve-bulk", { ids: [...selected] }), `${selected.size} approved`);

  // Bulk Text / Email: switch every chosen card to that channel and send. Consent is checked per patient.
  const [ask, setAsk] = useState<BulkAsk | null>(null);
  const [sending, setSending] = useState(false);
  const sendBulk = async () => {
    if (!ask) return;
    setSending(true);
    try {
      const r = await post<BulkResult>("/actions/bulk-send", { channel: ask.channel, ids: ask.ids });
      const skipped = r.skipped.reduce((n, s) => n + s.count, 0);
      toast(`${r.messages} message${r.messages === 1 ? "" : "s"} to ${r.sent} patient${r.sent === 1 ? "" : "s"} approved and sending` +
        (skipped ? ` · ${skipped} skipped (${r.skipped.map((s) => s.reason.toLowerCase()).join(", ")})` : ""));
      setAsk(null); setSelected(new Set()); await reload();
    } catch (e) { toast(e instanceof Error ? e.message : "Bulk send failed", true); }
    finally { setSending(false); }
  };

  const chips: { key: View; label: string }[] = [
    { key: "today", label: `Today (${data?.counts.today ?? 0})` },
    { key: "awaiting", label: `Awaiting approval (${data?.counts.awaiting ?? 0})` },
    { key: "sent", label: `Sent, waiting (${data?.counts.sent ?? 0})` },
    { key: "done", label: `Done today (${data?.counts.done ?? 0})` },
  ];

  return (
    <section className="page page--active">
      <Crumb items={["Workspace", "Today"]} />
      <h1 className="h1">{data?.heading ?? "Today"}</h1>
      <div className="sub">{data?.sub ?? " "}</div>
      <Chips items={chips} value={view} onChange={(v) => { setView(v); setSelected(new Set()); }} />

      {data && (view === "today" || view === "awaiting") && data.bulk.total > 0 && (
        <div className="bulksend">
          <div className="bulksend__text">
            <strong>Send to everyone waiting</strong>
            <span>{data.bulk.total} patient{data.bulk.total === 1 ? "" : "s"} · AI drafts are ready · patients without consent are skipped</span>
          </div>
          <div className="bulksend__btns">
            <button className="bulksend__btn" disabled={!data.bulk.sms}
              onClick={() => setAsk({ channel: "sms", ids: null, reach: data.bulk.sms, total: data.bulk.total })}>
              Text everyone <span className="bulksend__count">{data.bulk.sms}</span>
            </button>
            <button className="bulksend__btn" disabled={!data.bulk.email || !!data.bulk.email_problem}
              title={data.bulk.email_problem ?? undefined}
              onClick={() => setAsk({ channel: "email", ids: null, reach: data.bulk.email, total: data.bulk.total })}>
              Email everyone <span className="bulksend__count">{data.bulk.email}</span>
            </button>
            <button className="bulksend__btn" disabled={!data.bulk.both}
              title="Each patient gets every message they allow: text, email or both"
              onClick={() => setAsk({ channel: "both", ids: null, reach: data.bulk.both, total: data.bulk.total })}>
              Text + email everyone <span className="bulksend__count">{data.bulk.both}</span>
            </button>
          </div>
        </div>
      )}

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={6} height={230} /> : data && (
        data.cards.length === 0 ? (
          <Empty title={view === "today" ? "You are all caught up" : "Nothing here"}
            text={view === "today" ? "New patients appear here after the next daily sync." : undefined} />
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
        <Modal title={ask.channel === "both" ? `Send ${ask.ids ? "" : "everyone "}a text and email?` : `Send ${ask.ids ? "" : "everyone "}a ${WORD[ask.channel][0]}?`}
          sub={ask.ids
            ? `${ask.ids.length} selected patient${ask.ids.length === 1 ? "" : "s"} will get the AI-written ${WORD[ask.channel][0]}. Anyone without ${WORD[ask.channel][0]} consent is skipped.`
            : ask.channel === "both"
              ? `${ask.reach} of ${ask.total} waiting patients will get every message they allow: a text, an email, or both. The other ${ask.total - ask.reach} have no text or email consent and stay on your list.`
              : `${ask.reach} of ${ask.total} waiting patients will get their AI-written ${WORD[ask.channel][0]}. The other ${ask.total - ask.reach} have no ${WORD[ask.channel][0]} consent or contact and stay on your list.`}
          onClose={() => !sending && setAsk(null)}>
          <ul className="bulksend__checks">
            <li>Each message is personal: written by AI for that patient</li>
            <li>Consent, the 7-day limit and quiet hours are checked before anything goes out</li>
            <li>Patients replying STOP are opted out automatically</li>
          </ul>
          <div className="modal__actions">
            <button className="conn__btn" onClick={() => setAsk(null)} disabled={sending}>Cancel</button>
            <button className="conn__btn conn__btn--primary" onClick={sendBulk} disabled={sending || ask.reach === 0}>
              {sending ? "Sending…" : ask.channel === "both" ? `Send to ${ask.reach} patient${ask.reach === 1 ? "" : "s"}`
                : `Send ${ask.ids ? "" : ask.reach + " "}${WORD[ask.channel][ask.reach === 1 ? 0 : 1]}`}
            </button>
          </div>
        </Modal>
      )}

      {selected.size > 0 && (
        <div className="bulkbar" role="region" aria-label="Selected messages">
          <span>{selected.size} message{selected.size === 1 ? "" : "s"} selected · checked for consent before sending</span>
          <span style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button className="bulkbar__clear" onClick={() => setSelected(new Set())}>Clear</button>
            <button className="bulkbar__clear" onClick={() => setAsk({ channel: "sms", ids: [...selected], reach: selected.size, total: selected.size })}>As text</button>
            <button className="bulkbar__clear" disabled={!!data?.bulk.email_problem} title={data?.bulk.email_problem ?? undefined}
              onClick={() => setAsk({ channel: "email", ids: [...selected], reach: selected.size, total: selected.size })}>As email</button>
            <button className="bulkbar__clear" onClick={() => setAsk({ channel: "both", ids: [...selected], reach: selected.size, total: selected.size })}>Text + email</button>
            <button className="cta-btn" onClick={bulk}>Approve &amp; send {selected.size}</button>
          </span>
        </div>
      )}

      {data && (
        <div style={{ marginTop: "1.5rem", padding: "14px 16px", border: "1px solid var(--av-border)", borderRadius: 12, background: "var(--av-surface)", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
            <span style={{ color: "var(--av-text)", fontWeight: 500 }}>{data.footer.completed_today} completed today</span> · {money(data.footer.bookings_revenue)} in bookings
          </div>
        </div>
      )}
    </section>
  );
}

type Channel = "sms" | "email" | "call";
const NAMES: Record<Channel, string> = { sms: "text", email: "email", call: "call" };

/* Keeps every card about the same height: long text is cut after a few lines, with a Show more link. */
function Clamp({ children, lines = 4 }: { children: React.ReactNode; lines?: number }) {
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
        <button type="button" className="note__link" onClick={() => setOpen((v) => !v)}>{open ? "Show less" : "Show more"}</button>
      )}
    </>
  );
}

function Note({ card: c, view, checked, onCheck, run, refresh }: {
  card: Card; view: View; checked: boolean; onCheck: (on: boolean) => void;
  run: (fn: () => Promise<unknown>, ok: string) => Promise<void>; refresh: () => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [showScript, setShowScript] = useState(false);
  const [text, setText] = useState(c.preview.text);
  const [busy, setBusy] = useState(false);
  const [writing, setWriting] = useState<string | null>(null);  // shown while the AI works
  const toast = useToast();
  useEffect(() => { setText(c.preview.text); setEditing(false); }, [c.preview.text, c.channel]);

  const open = c.status === "awaiting_approval";
  const picks = (c.selected ?? []) as string[];
  const messages = picks.filter((k): k is "sms" | "email" => k === "sms" || k === "email");
  const withCall = picks.includes("call");
  const isTask = messages.length === 0;  // call only, or an in-person talking point: a person does it
  const selectable = open && !isTask && view !== "done";  // only messages can be sent in bulk
  const canPick = open && view !== "done" && c.channels.length > 0;
  const variant = c.variant !== "standard" ? ` note--${c.variant}` : "";

  const act = async (fn: () => Promise<unknown>, ok: string) => { setBusy(true); await run(fn, ok); setBusy(false); };
  const sendLabel = messages.length
    ? `Send ${messages.map((m) => NAMES[m]).join(" + ")}`
    : c.primary_label;
  const primary = () => isTask
    ? act(() => post(`/actions/${c.id}/called`, { outcome: c.channel === "in_person" ? "flagged" : "reached" }),
        c.channel === "in_person" ? "Flagged for the next visit" : "Marked as called")
    : act(() => post(`/actions/${c.id}/approve`, editing ? { body: text } : {}),
        `${messages.map((m) => NAMES[m][0].toUpperCase() + NAMES[m].slice(1)).join(" and ")} approved. Sending now.` +
        (withCall ? " Call task added." : ""));

  // Tick any mix of Text / Email / Call. The AI already wrote each version, so this is instant.
  const toggle = async (key: Channel) => {
    if (busy) return;
    const next = picks.includes(key) ? picks.filter((k) => k !== key) : [...picks, key];
    if (!next.length) { toast("Keep at least one way to reach the patient"); return; }
    setBusy(true); setWriting("Getting the drafts ready…");
    try {
      await post(`/actions/${c.id}/channels`, { channels: next });
      if (!next.some((k) => k !== "call")) onCheck(false);  // call-only cards are not sent in bulk
      await refresh();
    } catch (e) { toast(e instanceof Error ? e.message : "Could not change", true); }
    finally { setBusy(false); setWriting(null); }
  };
  const rewrite = async () => {
    setBusy(true); setWriting("AI is writing a new version…");
    try {
      const r = await post<{ rewrite: string }>(`/actions/${c.id}/rewrite`);
      toast(r.rewrite === "ok" ? "New version written" : "AI is busy. A standard version was used.", r.rewrite !== "ok");
      await refresh();
    } catch (e) { toast(e instanceof Error ? e.message : "Could not rewrite", true); }
    finally { setBusy(false); setWriting(null); }
  };

  return (
    <article className={`note${variant}`}>
      <div className="note__top">
        {/* Ticking a card adds it to the bulk bar. Call-only cards have no box: a person makes the call. */}
        {selectable && (
          <input type="checkbox" className="note__check" checked={checked}
            title="Select to send several cards at once"
            onChange={(e) => onCheck(e.target.checked)} aria-label={`Select ${c.patient.name}`} />
        )}
        <div className="note__identity">
          <div className="note__name">{c.patient.name}</div>
          <div className="note__context">{c.context}</div>
        </div>
        <span className={`note__badge badge--${c.badge.type}`}>{c.badge.label}</span>
      </div>
      <div className="note__action"><span className="note__action-label">Action:</span> {c.action}</div>

      {canPick && (
        <div className="note__reach">
          <span className="note__reach-label">Reach out by</span>
          <div className="note__channels" role="group" aria-label={`How to reach ${c.patient.name}`}>
            {c.channels.map((o) => {
              const on = picks.includes(o.key);
              return (
                <button key={o.key} type="button" aria-pressed={on}
                  className={`note__channel${on ? " note__channel--on" : ""}`}
                  disabled={!o.available || busy}
                  title={o.reason ?? (on ? `Remove ${o.label.toLowerCase()}` : `Add ${o.label.toLowerCase()}`)}
                  aria-label={o.available ? o.label : `${o.label}, not available: ${o.reason}`}
                  onClick={() => toggle(o.key)}>
                  <span className="note__tick" aria-hidden="true">{on ? "✓" : "+"}</span>{o.label}
                </button>
              );
            })}
          </div>
          <button type="button" className="note__rewrite" onClick={rewrite} disabled={busy} title="Ask the AI for a fresh version">
            Rewrite with AI
          </button>
        </div>
      )}
      {canPick && c.channels.some((o) => !o.available) && (
        <div className="note__reach-why">{c.channels.filter((o) => !o.available).map((o) => `${o.label}: ${o.reason}`).join(" · ")}</div>
      )}

      {writing ? (
        <div className="note__preview note__preview--plain note__writing" aria-live="polite">{writing}</div>
      ) : editing ? (
        <div className="note__preview note__preview--plain">
          <span className="note__preview-label">Edit {NAMES[messages[0] ?? "sms"]}:</span>
          <textarea className="note__edit" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} aria-label="Edit message" />
        </div>
      ) : c.previews?.length ? (
        <div className="note__drafts">
          {c.previews.map((pv) => (
            <div key={pv.channel} className={pv.channel === "call" ? "note__preview note__preview--plain" : "note__preview"}>
              {c.previews.length > 1 && <span className="note__pill">{pv.label}</span>}
              {pv.channel === "email" && pv.subject && <div className="note__subject">Subject: {pv.subject}</div>}
              {pv.channel === "call"
                ? <><Clamp lines={3}><span className="note__preview-label">Why call:</span> {pv.text}</Clamp>
                    {messages.length > 0 && pv.script && (
                      <button type="button" className="note__link" onClick={() => setShowScript((v) => !v)}>
                        {showScript ? "Hide call script" : "Show call script"}</button>
                    )}
                    {(showScript || messages.length === 0) && pv.script &&
                      <div className="note__script" style={{ marginTop: 8 }}><span className="note__preview-label">Script:</span> {pv.script}</div>}</>
                : <Clamp>&ldquo;{pv.text}&rdquo;</Clamp>}
            </div>
          ))}
        </div>
      ) : (
        <div className={c.preview.type === "context" ? "note__preview note__preview--plain" : "note__preview"}>
          {c.preview.type === "context"
            ? <><span className="note__preview-label">{c.preview.label}</span> {c.preview.text}</>
            : <>{c.channel === "email" && c.subject && <div className="note__subject">Subject: {c.subject}</div>}<Clamp>&ldquo;{c.preview.text}&rdquo;</Clamp></>}
          {showScript && c.call_script && <div className="note__script" style={{ marginTop: 8, fontStyle: "normal" }}><span className="note__preview-label">Script:</span> {c.call_script}</div>}
        </div>
      )}

      {c.ai_fallback && open && <div className="note__context" style={{ marginBottom: 8 }}>Standard draft: the AI was busy.</div>}
      {c.block_reason && <div className="note__context" style={{ marginBottom: 8 }}>Not sent: {c.block_reason.replace(/_/g, " ")}</div>}

      {open && view !== "done" && !isTask && withCall && (
        <div className="note__context" style={{ marginBottom: 8 }}>A call task for staff is added after sending.</div>
      )}
      {open && view !== "done" && (
        <div className="note__buttons">
          <button className="note__btn note__btn--primary" onClick={primary}
            disabled={busy || !c.ready || (editing && !text.trim())}>{sendLabel}</button>
          {isTask ? (
            c.channel !== "in_person" && !c.previews?.length && (
              <button className="note__btn note__btn--secondary" onClick={() => setShowScript((s) => !s)} disabled={busy}>Script</button>
            )
          ) : (
            <button className="note__btn note__btn--secondary" onClick={() => setEditing((e) => !e)} disabled={busy}>
              {editing ? "Cancel" : "Edit"}</button>
          )}
          <button className="note__btn note__btn--secondary" disabled={busy} aria-label={`Skip ${c.patient.name}`}
            onClick={() => act(() => post(`/actions/${c.id}/skip`), "Skipped")}>Skip</button>
        </div>
      )}
    </article>
  );
}
