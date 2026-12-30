"use client";
import { money } from "@/lib/api";
import { Empty, Metric } from "@/components/ui";
import { locale, T, useT } from "@/lib/i18n";

type Figures = { booked: number; returned: number; bookings: number; estimated_revenue: number; no_price: number; visit_day_sales: number | null };
export type Month = Figures & {
  month: string; updating: boolean; final_on: string; attribution_days: number; contacted: number; replied: number;
  positive: number; visits_with_sale: number; upcoming: number; possible_bookings: number;
  by_channel: (Figures & { channel: string })[];
};

const CHANNELS: Record<string, string> = { whatsapp: "WhatsApp", telephone: T("Telephone"), planity: "Planity", unknown: T("Unknown") };

const STEPS = [["contacted", T("Contacted")], ["replied", T("Replied")], ["positive", T("Positive replies")], ["booked", T("Booked")], ["returned", T("Returned")]] as const;

/** The month's figures: stat cards, the funnel and the booking channels, each in its own box. */
export function MonthlyReport({ data }: { data: Month }) {
  const { t, tn } = useT();
  const sales = (v: number | null) => (v === null ? t("No sales uploaded") : money(v));
  if (data.contacted === 0) return <Empty title={t("Nobody was contacted in this month")} />;
  return (
    <>
      <div className="metrics report-stats">
        <Metric className="report-stats__main" label={t("Estimated revenue")} value={money(data.estimated_revenue)}
          note={data.no_price ? t("Bookings with no price, not included: {n}", { n: data.no_price }) : null} />
        <Metric label={t("Visit-day sales")} value={sales(data.visit_day_sales)}
          note={data.visit_day_sales === null ? null : t("{n} of {total} visits have a sale", { n: data.visits_with_sale, total: data.bookings - data.upcoming })} />
        <Metric label={t("Booked")} value={String(data.booked)} note={data.upcoming ? tn(data.upcoming, "{n} visit still to come", "{n} visits still to come") : null} />
        <Metric label={t("Returned")} value={String(data.returned)} />
      </div>
      <div className="report-note">
        {t("Two different figures: the estimate is the price of the booked services, visit-day sales are what those patients paid on the day of the visit. They are never added together.")}
      </div>

      <div className="card report-card">
        <div className="card__title">{t("From contact to visit")}</div>
        <ol className="funnel">
          {STEPS.map(([key, label]) => (
            <li className="funnel__row" key={key}>
              <span className="funnel__label">{t(label)}</span>
              <span className="funnel__track" aria-hidden="true">
                <span className="funnel__fill" style={{ width: `${(100 * data[key]) / data.contacted}%` }} />
              </span>
              <span className="funnel__value">{data[key]}</span>
            </li>
          ))}
        </ol>
        {data.possible_bookings > 0 && (
          <div className="table__sub">{t("Possible bookings with no booking date, not counted: {n}", { n: data.possible_bookings })}</div>
        )}
      </div>

      <div className="card report-card">
        <div className="card__title">{t("By booking channel")}</div>
        <div className="report-scroll">
          <table className="table report-table report-table--stack">
            <thead>
              <tr><th>{t("Booking channel")}</th><th>{t("Booked")}</th><th>{t("Returned")}</th><th>{t("Estimated revenue")}</th><th>{t("No price")}</th><th>{t("Visit-day sales")}</th></tr>
            </thead>
            <tbody>
              {data.by_channel.map((c) => (
                <tr key={c.channel}>
                  <td className="table__name">{t(CHANNELS[c.channel] ?? c.channel)}</td><td data-label={t("Booked")}>{c.booked}</td><td data-label={t("Returned")}>{c.returned}</td>
                  <td data-label={t("Estimated revenue")}>{money(c.estimated_revenue)}</td>
                  <td data-label={t("No price")} className="report-muted">{c.no_price}</td>
                  <td data-label={t("Visit-day sales")}>{sales(c.visit_day_sales)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
