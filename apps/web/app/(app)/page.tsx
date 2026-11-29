"use client";
import { useState } from "react";
import { post, useApi, money } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Chips, Crumb, Empty, ErrorState, Loading } from "@/components/ui";

type Card = {
  id: string; patient: { id: string; name: string }; context: string; variant: string;
  badge: { label: string; type: string }; action: string; channel: "sms" | "email" | "call" | "in_person"; status: string;
  preview: { type: "message" | "context"; label?: string; text: string };
  subject: string | null; call_script: string | null; primary_label: string; secondary_label: string;
  ready: boolean; ai_fallback: boolean; edited: boolean; block_reason: string | null;
};
type Today = {
  heading: string; sub: string; counts: { today: number; awaiting: number; sent: number; done: number };
  cards: Card[]; footer: { completed_today: number; bookings_revenue: number };
};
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
                run={run} />
            ))}
          </div>
        )
      )}

      {selected.size > 0 && (
        <div className="bulkbar">
          <span>{selected.size} selected</span>
          <button className="cta-btn" onClick={bulk}>Approve selected</button>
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

function Note({ card: c, view, checked, onCheck, run }: {
  card: Card; view: View; checked: boolean; onCheck: (on: boolean) => void;
  run: (fn: () => Promise<unknown>, ok: string) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [showScript, setShowScript] = useState(false);
  const [text, setText] = useState(c.preview.text);
  const [busy, setBusy] = useState(false);
  const isCall = c.channel === "call" || c.channel === "in_person";  // a task for a person, not a message
  const open = c.status === "awaiting_approval";
  const selectable = open && !isCall && view !== "done";  // only messages can be approved in bulk
  const variant = c.variant !== "standard" ? ` note--${c.variant}` : "";

  const act = async (fn: () => Promise<unknown>, ok: string) => { setBusy(true); await run(fn, ok); setBusy(false); };
  const primary = () => isCall
    ? act(() => post(`/actions/${c.id}/called`, { outcome: c.channel === "in_person" ? "flagged" : "reached" }),
        c.channel === "in_person" ? "Flagged for the next visit" : "Marked as called")
    : act(() => post(`/actions/${c.id}/approve`, editing ? { body: text } : {}), "Approved. Sending now.");
  const secondary = () => (isCall ? setShowScript((s) => !s) : setEditing((e) => !e));

  return (
    <article className={`note${variant}`}>
      <div className="note__top">
        <input type="checkbox" className="note__check" checked={checked} disabled={!selectable}
          title={isCall && open ? "Call tasks are completed with Mark as called" : undefined}
          onChange={(e) => onCheck(e.target.checked)} aria-label={`Select ${c.patient.name}`} />
        <div className="note__identity">
          <div className="note__name">{c.patient.name}</div>
          <div className="note__context">{c.context}</div>
        </div>
        <span className={`note__badge badge--${c.badge.type}`}>{c.badge.label}</span>
      </div>
      <div className="note__action"><span className="note__action-label">Action:</span> {c.action}</div>

      {editing ? (
        <div className="note__preview note__preview--plain">
          <textarea className="note__edit" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} aria-label="Edit message" />
        </div>
      ) : (
        <div className={c.preview.type === "context" ? "note__preview note__preview--plain" : "note__preview"}>
          {c.preview.type === "context"
            ? <><span className="note__preview-label">{c.preview.label}</span> {c.preview.text}</>
            : `"${c.preview.text}"`}
          {showScript && c.call_script && <div className="note__script" style={{ marginTop: 8, fontStyle: "normal" }}><span className="note__preview-label">Script:</span> {c.call_script}</div>}
        </div>
      )}

      {c.ai_fallback && open && <div className="note__context" style={{ marginBottom: 8 }}>Template draft: the AI was not available.</div>}
      {c.block_reason && <div className="note__context" style={{ marginBottom: 8 }}>Not sent: {c.block_reason.replace(/_/g, " ")}</div>}

      {open && view !== "done" && (
        <div className="note__buttons">
          <button className="note__btn note__btn--primary" onClick={primary} disabled={busy || !c.ready || (editing && !text.trim())}>{c.primary_label}</button>
          <button className="note__btn note__btn--secondary" onClick={secondary} disabled={busy}>{editing ? "Cancel" : c.secondary_label}</button>
          {(editing || showScript) && (
            <button className="note__btn note__btn--secondary" disabled={busy} aria-label={`Skip ${c.patient.name}`}
              onClick={() => act(() => post(`/actions/${c.id}/skip`), "Skipped")}>Skip</button>
          )}
        </div>
      )}
    </article>
  );
}
