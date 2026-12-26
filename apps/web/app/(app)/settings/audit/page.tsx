"use client";
import { useCan } from "@/components/me";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { Empty, ErrorState, Loading, MenuChip, SectionHead } from "@/components/ui";
import { locale, tr, useT } from "@/lib/i18n";

type Ev = { id: number; ts: string; summary: string; status: string; event_type: string; actor: string };
type Group = "all" | "approvals" | "sent" | "replies" | "escalations";
// Events saved before the "done" status existed carry "queued". Only these event types are really waiting.
const WAITING = ["action_created", "ai_draft", "rescheduled"];
const shown = (l: { status: string; event_type: string }) => (l.status === "queued" && !WAITING.includes(l.event_type) ? "done" : l.status);

function when(iso: string) {
  const d = new Date(iso), now = new Date();
  const hm = d.toLocaleTimeString(locale(), { hour: "2-digit", minute: "2-digit", hour12: false });
  const days = Math.floor((new Date(now.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 86400000);
  if (days <= 0) return hm;
  if (days === 1) return `${tr("Yesterday")} ${hm}`;
  return `${d.toLocaleDateString(locale(), { day: "numeric", month: "short" })} ${hm}`;
}

export default function AuditPage() {
  const can = useCan();
  const { t, ts } = useT();
  const LABEL: Record<string, string> = { sent: t("Sent"), queued: t("Queued"), escalated: t("Escalated"), replied: t("Replied"), done: t("Done") };
  const [group, setGroup] = useState<Group>("all");
  const [days, setDays] = useState(7);
  const q = `group=${group === "all" ? "" : group}&days=${days}`;
  const { data, error, loading, reload } = useApi<Ev[]>(`/audit?${q}`);
  const chips: { key: Group; label: string }[] = [
    { key: "all", label: t("All actions") }, { key: "approvals", label: t("Approvals") }, { key: "sent", label: t("Messages sent") },
    { key: "replies", label: t("Replies received") }, { key: "escalations", label: t("Escalations") },
  ];

  return (
    <>
      <SectionHead title={t("Audit log")}
        sub={t("Every message, approval and outcome, with who did it. Entries can never be edited or deleted.")}
        actions={<>
          {can("audit.export") && <><a className="conn__btn" href={`/api/audit/export.csv?${q}`}><i className="ti ti-download" aria-hidden="true" /> {t("CSV")}</a>
          <a className="conn__btn" href={`/api/audit/export.pdf?${q}`}><i className="ti ti-file-type-pdf" aria-hidden="true" /> {t("PDF report")}</a></>}
        </>} />

      <div className="chips">
        {chips.map((c) => (
          <button key={c.key} className={`chip${c.key === group ? " chip--active" : ""}`} onClick={() => setGroup(c.key)}>{c.label}</button>
        ))}
        <MenuChip label={t("Last {n} days", { n: days })} options={[7, 30, 90].map((d) => ({ key: String(d), label: t("Last {n} days", { n: d }) }))} onPick={(k) => setDays(Number(k))} />
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={5} height={44} /> : data && data.length === 0 ? (
        <Empty title={t("No events in this period")} />
      ) : (
        <div className="table-wrap">
          <div className="log">
            {data?.map((l) => (
              <div className="log__row" key={l.id}>
                <div className="log__time">{when(l.ts)}</div>
                <div>{l.summary}</div>
                <div><span className={`log__status log__status--${shown(l)}`}>{LABEL[shown(l)] ?? ts(shown(l))}</span></div>
                <div style={{ fontSize: 12, color: "var(--av-text-muted)", textAlign: "right" }}>{l.actor}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  );
}
