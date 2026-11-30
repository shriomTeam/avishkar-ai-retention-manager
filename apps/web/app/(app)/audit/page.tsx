"use client";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { Crumb, Empty, ErrorState, Loading, MenuChip } from "@/components/ui";

type Ev = { id: number; ts: string; summary: string; status: string; event_type: string; actor: string };
type Group = "all" | "approvals" | "sent" | "replies" | "escalations";
const LABEL: Record<string, string> = { sent: "Sent", queued: "Queued", escalated: "Escalated", replied: "Replied", done: "Done" };
// Events saved before the "done" status existed carry "queued". Only these event types are really waiting.
const WAITING = ["action_created", "ai_draft", "rescheduled"];
const shown = (l: { status: string; event_type: string }) => (l.status === "queued" && !WAITING.includes(l.event_type) ? "done" : l.status);

function when(iso: string) {
  const d = new Date(iso), now = new Date();
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  const days = Math.floor((new Date(now.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 86400000);
  if (days <= 0) return hm;
  if (days === 1) return `Yesterday ${hm}`;
  return `${d.toLocaleDateString([], { day: "numeric", month: "short" })} ${hm}`;
}

export default function AuditPage() {
  const [group, setGroup] = useState<Group>("all");
  const [days, setDays] = useState(7);
  const q = `group=${group === "all" ? "" : group}&days=${days}`;
  const { data, error, loading, reload } = useApi<Ev[]>(`/audit?${q}`);
  const chips: { key: Group; label: string }[] = [
    { key: "all", label: "All actions" }, { key: "approvals", label: "Approvals" }, { key: "sent", label: "Messages sent" },
    { key: "replies", label: "Replies received" }, { key: "escalations", label: "Escalations" },
  ];

  return (
    <section className="page page--active">
      <Crumb items={["Workspace", "System", "Audit log"]} />
      <h1 className="h1">Audit log</h1>
      <div className="sub">Every message, every approval, every outcome. HIPAA &amp; TCPA compliant record of all patient outreach.</div>

      <div className="chips">
        {chips.map((c) => (
          <button key={c.key} className={`chip${c.key === group ? " chip--active" : ""}`} onClick={() => setGroup(c.key)}>{c.label}</button>
        ))}
        <MenuChip label={`Last ${days} days`} options={[7, 30, 90].map((d) => ({ key: String(d), label: `Last ${d} days` }))} onPick={(k) => setDays(Number(k))} />
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={5} height={44} /> : data && data.length === 0 ? (
        <Empty title="No events in this period" />
      ) : (
        <div className="table-wrap">
          <div className="log">
            {data?.map((l) => (
              <div className="log__row" key={l.id}>
                <div className="log__time">{when(l.ts)}</div>
                <div>{l.summary}</div>
                <div><span className={`log__status log__status--${shown(l)}`}>{LABEL[shown(l)] ?? shown(l)}</span></div>
                <div style={{ fontSize: 12, color: "var(--av-text-muted)", textAlign: "right" }}>{l.actor}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div style={{ marginTop: "1rem", display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
        <span style={{ fontSize: 13, color: "var(--av-text-muted)" }}>Export for compliance:</span>
        <a className="table__btn table__btn--ghost" href={`/api/audit/export.csv?${q}`} style={{ textDecoration: "none" }}>
          <i className="ti ti-download" style={{ fontSize: 14, verticalAlign: "middle", marginRight: 4 }} />CSV</a>
        <a className="table__btn table__btn--ghost" href={`/api/audit/export.pdf?${q}`} style={{ textDecoration: "none" }}>
          <i className="ti ti-file-type-pdf" style={{ fontSize: 14, verticalAlign: "middle", marginRight: 4 }} />PDF audit report</a>
      </div>
    </section>
  );
}
