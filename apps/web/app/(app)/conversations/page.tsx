"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ApiError, post, useApi } from "@/lib/api";
import { Crumb, Empty, ErrorState, Loading } from "@/components/ui";
import { useToast } from "@/components/toast";

type Row = { patient_id: string; name: string; channel: string; direction: "in" | "out"; preview: string; at: string; state: string; state_label: string };
type Msg = { id: string; direction: "in" | "out"; channel: string; subject: string | null; text: string; at: string; status: string; error: string | null; sender: string };
type Pending = { id: string; kind: string; channel: string; context: string; draft: string; can_send: boolean };
type Thread = {
  patient: { id: string; name: string; phone: string | null; sms_opt_in: boolean; sms_opted_out: boolean };
  auto_reply: boolean; waiting: number; messages: Msg[]; pending: Pending[];
};
type Filter = "all" | "needs_reply";

function when(iso: string) {
  const d = new Date(iso), now = new Date();
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  const days = Math.floor((new Date(now.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 86400000);
  if (days <= 0) return hm;
  if (days === 1) return `Yesterday ${hm}`;
  return `${d.toLocaleDateString([], { day: "numeric", month: "short" })} ${hm}`;
}

export default function ConversationsPage() {
  const [filter, setFilter] = useState<Filter>("all");
  const [sel, setSel] = useState<string | null>(null);
  const list = useApi<Row[]>(`/conversations?filter=${filter}`);
  const rows = list.data ?? [];
  const active = sel ?? rows[0]?.patient_id ?? null;
  const [mobileThread, setMobileThread] = useState(false);

  // New replies arrive while the page is open.
  const reloadList = list.reload;
  useEffect(() => { const t = setInterval(reloadList, 20000); return () => clearInterval(t); }, [reloadList]);

  return (
    <section className="page page--active">
      <Crumb items={["Workspace", "Daily", "Conversations"]} />
      <h1 className="h1">Conversations</h1>
      <div className="sub">Every text between your clinic, the AI agent and your patients. When auto-reply is off, the agent writes a draft and you approve it here.</div>

      <div className="chips">
        {([["all", "All conversations"], ["needs_reply", "Needs a reply"]] as [Filter, string][]).map(([k, l]) => (
          <button key={k} className={`chip${k === filter ? " chip--active" : ""}`} onClick={() => setFilter(k)}>{l}</button>
        ))}
      </div>

      {list.error ? <ErrorState message={list.error} onRetry={list.reload} /> : list.loading && !list.data ? <Loading rows={4} height={64} /> : rows.length === 0 ? (
        <Empty title={filter === "all" ? "No conversations yet" : "Nothing needs a reply"}
          text={filter === "all" ? "Messages appear here after you send a text or a patient writes to your number." : "Every patient message has an answer."} />
      ) : (
        <div className={`conv${mobileThread ? " conv--thread" : ""}`}>
          <div className="conv__list" role="list">
            {rows.map((r) => (
              <button key={r.patient_id} role="listitem" className={`conv__item${r.patient_id === active ? " conv__item--active" : ""}`}
                onClick={() => { setSel(r.patient_id); setMobileThread(true); }}>
                <span className="conv__top"><span className="conv__name">{r.name}</span><span className="conv__time">{when(r.at)}</span></span>
                <span className="conv__preview">{r.direction === "out" ? "You: " : ""}{r.preview}</span>
                <span className={`conv__state conv__state--${r.state}`}>{r.state_label}</span>
              </button>
            ))}
          </div>
          {active && <ThreadView key={active} id={active} onChanged={list.reload} onBack={() => setMobileThread(false)} />}
        </div>
      )}
    </section>
  );
}

function ThreadView({ id, onChanged, onBack }: { id: string; onChanged: () => void; onBack: () => void }) {
  const { data, error, reload } = useApi<Thread>(`/conversations/${id}`);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [data?.messages.length]);
  const refresh = () => {
    reload(); onChanged();
    setTimeout(() => { reload(); onChanged(); }, 3000);  // the worker sends the text a moment after approval
  };
  useEffect(() => { const t = setInterval(reload, 20000); return () => clearInterval(t); }, [reload]);

  if (error) return <div className="conv__thread"><ErrorState message={error} onRetry={reload} /></div>;
  if (!data) return <div className="conv__thread"><Loading rows={3} height={56} /></div>;
  const { patient } = data;
  return (
    <div className="conv__thread">
      <div className="conv__head">
        <button className="table__btn table__btn--ghost conv__back" onClick={onBack}><i className="ti ti-arrow-left" /> Back</button>
        <div>
          <div className="conv__title">{patient.name}</div>
          <div className="conv__meta">{patient.phone ?? "No phone"}{patient.sms_opted_out ? " · Opted out of texts" : ""}</div>
        </div>
        <span className={`conv__auto conv__auto--${data.auto_reply ? "on" : "off"}`}>Auto-reply {data.auto_reply ? "on" : "off"}</span>
      </div>

      <div className="conv__msgs">
        {data.messages.map((m) => (
          <div key={m.id} className={`bubble bubble--${m.direction}`}>
            {m.subject && <div className="bubble__subject">{m.subject}</div>}
            <div className="bubble__text">{m.text}</div>
            <div className="bubble__meta">
              {m.sender} · {when(m.at)}{m.channel === "email" ? " · Email" : ""}{m.status === "failed" ? ` · Failed${m.error ? `: ${m.error}` : ""}` : ""}
            </div>
          </div>
        ))}
        {data.pending.map((d) => <Draft key={d.id} d={d} patientId={id} waiting={data.waiting} autoReply={data.auto_reply} onDone={refresh} />)}
        <div ref={end} />
      </div>
      {!data.auto_reply && data.pending.length === 0 && (
        <div className="conv__hint">Auto-reply is off. New patient messages get a draft here for you to approve. <Link href="/settings/connections">Change in Settings › Connections</Link></div>
      )}
    </div>
  );
}

function Draft({ d, patientId, waiting, autoReply, onDone }: { d: Pending; patientId: string; waiting: number; autoReply: boolean; onDone: () => void }) {
  const [text, setText] = useState(d.draft);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const toast = useToast();
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setErr(null);
    try { await fn(); toast(ok); onDone(); } catch (x) { setErr(x instanceof ApiError || x instanceof Error ? x.message : "Could not do that"); }
    setBusy(false);
  };

  if (!d.can_send) {
    return (
      <div className="draft draft--human" role="status">
        <div className="draft__title"><i className="ti ti-user-exclamation" /> This message needs a person</div>
        <div className="draft__text">{d.draft || d.context}</div>
        <div className="draft__help">
          Answer the patient yourself (call or text). Then click Resolve so the agent can answer the next messages.
          {waiting > 0 && <> <strong>{waiting} text{waiting === 1 ? " is" : "s are"} waiting.</strong> The agent will write one reply to the newest text, using the whole thread.</>}
        </div>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="draft__actions">
          <button className="table__btn" disabled={busy}
            onClick={() => run(() => post(`/conversations/${patientId}/resolve`), waiting > 0 ? "Resolved. The agent is writing a reply to the newest text." : "Resolved. The agent will answer the next message.")}>
            Resolve</button>
          <Link href="/" className="table__btn table__btn--ghost" style={{ textDecoration: "none", display: "inline-block" }}>Open Today</Link>
        </div>
      </div>
    );
  }
  return (
    <div className="draft">
      <div className="draft__title"><i className="ti ti-sparkles" /> AI draft reply · waiting for your approval</div>
      <textarea className="note__edit" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)} aria-label="Draft reply" />
      {err && <div className="form-error" role="alert">{err}</div>}
      <div className="draft__actions">
        <button className="table__btn" disabled={busy || !text.trim()}
          onClick={() => run(() => post(`/actions/${d.id}/approve`, text !== d.draft ? { body: text } : {}), "Reply approved. It goes out now.")}>Approve &amp; send</button>
        <button className="table__btn table__btn--ghost" disabled={busy}
          onClick={() => run(() => post(`/actions/${d.id}/skip`), "Draft skipped.")}>Skip</button>
      </div>
      {!autoReply && <div className="draft__help">Texts go out only between 9:00 and 21:00 in the clinic time zone, and never to a patient who opted out.</div>}
    </div>
  );
}
