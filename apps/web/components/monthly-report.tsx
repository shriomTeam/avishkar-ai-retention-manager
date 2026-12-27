"use client";
import { money, useApi } from "@/lib/api";
import { Empty, ErrorState, Loading, Metric } from "@/components/ui";
import { locale, T, useT } from "@/lib/i18n";

type Figures = { booked: number; returned: number; bookings: number; estimated_revenue: number; no_price: number; visit_day_sales: number | null };
type Month = Figures & {
  month: string; updating: boolean; final_on: string; attribution_days: number; contacted: number; replied: number;
  positive: number; visits_with_sale: number; upcoming: number; possible_bookings: number;
  by_channel: (Figures & { channel: string })[];
};

const CHANNELS: Record<string, string> = { whatsapp: "WhatsApp", telephone: T("Telephone"), planity: "Planity", unknown: T("Unknown") };

export function MonthlyReport({ month }: { month: string }) {
  const { t } = useT();
  const { data, error, loading, reload } = useApi<Month>(`/reports/monthly?month=${month}`);
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data || (loading && data.month !== month)) return <Loading rows={2} height={90} />;
  const sales = (v: number | null) => (v === null ? t("No sales uploaded") : money(v));
  return (
    <>
      {data.updating && (
        <div className="table__sub" role="status" style={{ marginBottom: 12 }}>
          <strong>{t("Still updating.")}</strong>{" "}
          {t("Bookings can still count for this month until {date}.", { date: new Date(`${data.final_on}T12:00:00`).toLocaleDateString(locale(), { dateStyle: "long" }) })}
        </div>
      )}
      {data.contacted === 0 ? <Empty title={t("Nobody was contacted in this month")} /> : (
        <>
          <div className="metrics">
            <Metric label={t("Contacted")} value={String(data.contacted)} />
            <Metric label={t("Replied")} value={String(data.replied)} delta={t("{n} positive", { n: data.positive })} />
            <Metric label={t("Booked")} value={String(data.booked)} delta={data.upcoming ? t("{n} visits still to come", { n: data.upcoming }) : null} />
            <Metric label={t("Returned")} value={String(data.returned)} />
          </div>
          <div className="metrics">
            <Metric label={t("Estimated revenue")} value={money(data.estimated_revenue)}
              delta={data.no_price ? t("Bookings with no price, not included: {n}", { n: data.no_price }) : null} />
            <Metric label={t("Visit-day sales")} value={sales(data.visit_day_sales)}
              delta={data.visit_day_sales === null ? null : t("{n} of {total} visits have a sale", { n: data.visits_with_sale, total: data.bookings - data.upcoming })} />
          </div>
          <div className="table__sub" style={{ marginBottom: 12 }}>
            {t("Two different figures: the estimate is the price of the booked services, visit-day sales are what those patients paid on the day of the visit. They are never added together.")}
          </div>
          <table className="table">
            <thead>
              <tr><th>{t("Booking channel")}</th><th>{t("Booked")}</th><th>{t("Returned")}</th><th>{t("Estimated revenue")}</th><th>{t("No price")}</th><th>{t("Visit-day sales")}</th></tr>
            </thead>
            <tbody>
              {data.by_channel.map((c) => (
                <tr key={c.channel}>
                  <td>{t(CHANNELS[c.channel] ?? c.channel)}</td><td>{c.booked}</td><td>{c.returned}</td>
                  <td>{money(c.estimated_revenue)}</td><td>{c.no_price}</td><td>{sales(c.visit_day_sales)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.possible_bookings > 0 && (
            <div className="table__sub">{t("Possible bookings with no booking date, not counted: {n}", { n: data.possible_bookings })}</div>
          )}
        </>
      )}
    </>
  );
}
