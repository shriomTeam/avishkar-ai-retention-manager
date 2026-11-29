"use client";
import { useApi, money } from "@/lib/api";
import { Crumb, Empty, ErrorState, Loading, Metric } from "@/components/ui";

type R = {
  metrics: { patients_recovered: number; patients_recovered_prev: number; revenue_recovered: number; revenue_recovered_prev: number; messages_sent: number; reply_rate: number; bookings: number; msg_to_book_rate: number };
  weekly_bookings: { label: string; value: number }[];
  revenue_by_action: { label: string; revenue: number }[];
  by_provider: { name: string; bookings: number }[];
  by_treatment: { name: string; patients: number; revenue: number }[];
  message_quality: { approved_as_drafted: number; edited: number; skipped: number; escalated: number };
};

const pct = (now: number, prev: number) => (prev > 0 ? `${now >= prev ? "↑" : "↓"} ${Math.abs(Math.round((100 * (now - prev)) / prev))}% vs prior 30d` : null);

function Breakdown({ rows }: { rows: [string, string][] }) {
  if (rows.length === 0) return <div className="table__sub">No data yet</div>;
  return (
    <div className="breakdown">
      {rows.map(([l, v]) => (
        <div className="breakdown__row" key={l}><span className="breakdown__label">{l}</span><span className="breakdown__value">{v}</span></div>
      ))}
    </div>
  );
}

export default function ReportsPage() {
  const { data, error, loading, reload } = useApi<R>("/reports?days=30");
  const m = data?.metrics;
  const max = Math.max(1, ...(data?.weekly_bookings ?? []).map((b) => b.value));
  const dRev = m ? m.revenue_recovered - m.revenue_recovered_prev : 0;

  return (
    <section className="page page--active">
      <Crumb items={["Workspace", "Reports"]} />
      <h1 className="h1">Reports</h1>
      <div className="sub">What Avishkar has recovered for you. Last 30 days.</div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={90} /> : data && m && (
        <>
          <div className="metrics">
            <Metric label="Patients recovered" value={String(m.patients_recovered)} delta={pct(m.patients_recovered, m.patients_recovered_prev)} />
            <Metric label="Revenue recovered" value={money(m.revenue_recovered)} delta={m.revenue_recovered_prev > 0 ? `${dRev >= 0 ? "↑" : "↓"} ${money(Math.abs(dRev))} vs prior 30d` : null} />
            <Metric label="Messages sent" value={String(m.messages_sent)} delta={`${m.reply_rate}% reply rate`} />
            <Metric label="Bookings generated" value={String(m.bookings)} delta={`${m.msg_to_book_rate}% msg-to-book rate`} />
          </div>

          <h2 className="h2">Bookings recovered per week</h2>
          {data.weekly_bookings.every((b) => b.value === 0) ? <Empty title="No bookings yet" text="Bookings that follow your outreach appear here." /> : (
            <div className="bars" style={{ marginBottom: 28 }}>
              {data.weekly_bookings.map((b) => (
                <div className="bar" key={b.label} style={{ height: Math.max(Math.round((b.value / max) * 140), 2) }}>
                  <div className="bar__value">{b.value}</div>
                  <div className="bar__label">{b.label}</div>
                </div>
              ))}
            </div>
          )}

          <h2 className="h2">By action type</h2>
          <div className="report-row">
            <div className="card"><div className="card__title">Revenue by action type</div>
              <Breakdown rows={data.revenue_by_action.map((r) => [r.label, money(r.revenue)])} /></div>
            <div className="card"><div className="card__title">Top performing provider</div>
              <Breakdown rows={data.by_provider.map((r) => [r.name, `${r.bookings} bookings`])} /></div>
          </div>

          <h2 className="h2">By treatment</h2>
          <div className="report-row">
            <div className="card"><div className="card__title">Reactivation by treatment</div>
              <Breakdown rows={data.by_treatment.map((r) => [r.name, `${r.patients} patients · ${money(r.revenue)}`])} /></div>
            <div className="card"><div className="card__title">Message quality</div>
              <Breakdown rows={[
                ["Approved as drafted", `${data.message_quality.approved_as_drafted}%`],
                ["Edited before sending", `${data.message_quality.edited}%`],
                ["Skipped", `${data.message_quality.skipped}%`],
                ["Escalated to human", `${data.message_quality.escalated}%`],
              ]} /></div>
          </div>
        </>
      )}
    </section>
  );
}
