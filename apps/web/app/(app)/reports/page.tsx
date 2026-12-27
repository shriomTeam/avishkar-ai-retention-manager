"use client";
import { useState } from "react";
import { useApi, money } from "@/lib/api";
import { useMe } from "@/components/me";
import { MonthlyReport, type Month } from "@/components/monthly-report";
import { WhatsAppCost } from "@/components/whatsapp-cost";
import { Crumb, Empty, ErrorState, Loading, Metric } from "@/components/ui";
import { locale, tr, useT } from "@/lib/i18n";

type R = {
  metrics: { patients_recovered: number; patients_recovered_prev: number; revenue_recovered: number; revenue_recovered_prev: number; messages_sent: number; reply_rate: number; bookings: number; possible_bookings: number; msg_to_book_rate: number };
  weekly_bookings: { label: string; value: number }[];
  revenue_by_action: { label: string; revenue: number }[];
  by_provider: { name: string; bookings: number }[];
  by_treatment: { name: string; patients: number; revenue: number }[];
  message_quality: { approved_as_drafted: number; edited: number; skipped: number; escalated: number };
};

const pct = (now: number, prev: number) => (prev > 0 ? tr("{arrow} {n}% vs prior 30d", { arrow: now >= prev ? "↑" : "↓", n: Math.abs(Math.round((100 * (now - prev)) / prev)) }) : null);

function Breakdown({ rows }: { rows: [string, string][] }) {
  const { t } = useT();
  if (rows.length === 0) return <div className="table__sub">{t("No data yet")}</div>;
  return (
    <div className="breakdown">
      {rows.map(([l, v]) => (
        <div className="breakdown__row" key={l}><span className="breakdown__label">{l}</span><span className="breakdown__value">{v}</span></div>
      ))}
    </div>
  );
}

export default function ReportsPage() {
  const { t, tn, ts } = useT();
  const { data, error, loading, reload } = useApi<R>("/reports?days=30");
  const m = data?.metrics;
  const max = Math.max(1, ...(data?.weekly_bookings ?? []).map((b) => b.value));
  const dRev = m ? m.revenue_recovered - m.revenue_recovered_prev : 0;
  // The month starts as the current one on the clinic's clock.
  const zone = useMe()?.tenant.timezone;
  const thisMonth = new Date().toLocaleDateString("sv-SE", { timeZone: zone }).slice(0, 7);
  const [month, setMonth] = useState(thisMonth);
  const monthly = useApi<Month>(`/reports/monthly?month=${month}`);
  const report = monthly.data?.month === month ? monthly.data : null;  // never show another month's figures

  return (
    <section className="page page--active">
      <Crumb items={[t("Workspace"), t("Reports")]} />
      <div className="report-head">
        <h1 className="h1">{t("Reports")}</h1>
        <div className="report-head__controls">
          {report?.updating && <span className="risk-pill badge--high" role="status">{t("Still updating")}</span>}
          <input className="input" type="month" aria-label={t("Month")} value={month} max={thisMonth} onChange={(e) => e.target.value && setMonth(e.target.value)} />
        </div>
      </div>
      <div className="sub">
        {t("Counted by the month of the message or call, on the clinic's clock. Each patient counts once.")}
        {report?.updating && ` ${t("Bookings can still count for this month until {date}.", { date: new Date(`${report.final_on}T12:00:00`).toLocaleDateString(locale(), { dateStyle: "long" }) })}`}
      </div>

      {monthly.error ? <ErrorState message={monthly.error} onRetry={monthly.reload} />
        : report ? <MonthlyReport data={report} /> : <Loading rows={3} height={110} />}
      <WhatsAppCost month={month} />

      <h2 className="h2">{t("Last 30 days")}</h2>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={90} /> : data && m && (
        <>
          <div className="metrics">
            <Metric label={t("Patients recovered")} value={String(m.patients_recovered)} delta={pct(m.patients_recovered, m.patients_recovered_prev)} />
            <Metric label={t("Revenue recovered")} value={money(m.revenue_recovered)} delta={m.revenue_recovered_prev > 0 ? t("{arrow} {amount} vs prior 30d", { arrow: dRev >= 0 ? "↑" : "↓", amount: money(Math.abs(dRev)) }) : null} />
            <Metric label={t("Messages sent")} value={String(m.messages_sent)} delta={t("{n}% reply rate", { n: m.reply_rate })} />
            <Metric label={t("Bookings generated")} value={String(m.bookings)} delta={t("{n}% msg-to-book rate", { n: m.msg_to_book_rate })} />
          </div>
          {m.possible_bookings > 0 && (
            <div className="table__sub" style={{ marginBottom: 20 }}>
              {tn(m.possible_bookings, "Possible booking, date unknown: {n} patient.", "Possible bookings, date unknown: {n} patients.")}{" "}
              {t("Their file has no booking date, so they are not counted above.")}
            </div>
          )}

          <h2 className="h2">{t("Bookings recovered per week")}</h2>
          {data.weekly_bookings.every((b) => b.value === 0) ? <Empty title={t("No bookings yet")} text={t("Bookings that follow your outreach appear here.")} /> : (
            <div className="bars" style={{ marginBottom: 28 }}>
              {data.weekly_bookings.map((b) => (
                <div className="bar" key={b.label} style={{ height: Math.max(Math.round((b.value / max) * 140), 2) }}>
                  <div className="bar__value">{b.value}</div>
                  <div className="bar__label">{ts(b.label)}</div>
                </div>
              ))}
            </div>
          )}

          <h2 className="h2">{t("By action type")}</h2>
          <div className="report-row">
            <div className="card"><div className="card__title">{t("Revenue by action type")}</div>
              <Breakdown rows={data.revenue_by_action.map((r) => [ts(r.label), money(r.revenue)])} /></div>
            <div className="card"><div className="card__title">{t("Top performing provider")}</div>
              <Breakdown rows={data.by_provider.map((r) => [ts(r.name), tn(r.bookings, "{n} booking", "{n} bookings")])} /></div>
          </div>

          <h2 className="h2">{t("By treatment")}</h2>
          <div className="report-row">
            <div className="card"><div className="card__title">{t("Reactivation by treatment")}</div>
              <Breakdown rows={data.by_treatment.map((r) => [r.name, `${tn(r.patients, "{n} patient", "{n} patients")} · ${money(r.revenue)}`])} /></div>
            <div className="card"><div className="card__title">{t("Message quality")}</div>
              <Breakdown rows={[
                [t("Approved as drafted"), `${data.message_quality.approved_as_drafted}%`],
                [t("Edited before sending"), `${data.message_quality.edited}%`],
                [t("Skipped"), `${data.message_quality.skipped}%`],
                [t("Escalated to human"), `${data.message_quality.escalated}%`],
              ]} /></div>
          </div>
        </>
      )}
    </section>
  );
}
