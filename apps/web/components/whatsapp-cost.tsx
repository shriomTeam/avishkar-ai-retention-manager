"use client";
import { useState } from "react";
import { api, useApi } from "@/lib/api";
import { useMe } from "@/components/me";
import { useToast } from "@/components/toast";
import { Empty, ErrorState, Loading, Metric } from "@/components/ui";
import { locale, T, useT } from "@/lib/i18n";

type Sum = { messages: number; unpriced: number; costs: Record<string, number> };
type Report = { month: string; connected: boolean; days: (Sum & { date: string })[]; total: Sum | null };
type Rate = { id: string; country: string; category: string; currency: string; price: number };

const CATEGORIES: Record<string, string> = { marketing: T("Marketing"), utility: T("Utility"), authentication: T("Authentication"), service: T("Service messages") };
const amount = (n: number, currency: string) =>
  n.toLocaleString(locale(), { style: "currency", currency, currencyDisplay: "narrowSymbol", minimumFractionDigits: 2, maximumFractionDigits: 4 });

export function WhatsAppCost({ month }: { month: string }) {
  const { t } = useT();
  const { data, error, reload } = useApi<Report>(`/whatsapp/report?month=${month}`);
  const cost = (s: Sum) =>
    [...Object.entries(s.costs).map(([c, n]) => amount(n, c)), s.unpriced ? t("Unpriced: {n}", { n: s.unpriced }) : null]
      .filter(Boolean).join(" · ");
  return (
    <>
      <h2 className="h2">{t("WhatsApp cost")}</h2>
      {error ? <ErrorState message={error} onRetry={reload} /> : !data ? <Loading rows={1} height={60} />
        : !data.connected ? <Empty title={t("WhatsApp not connected")} />
        : !data.total || data.total.messages === 0 ? <Empty title={t("No WhatsApp messages delivered in this month")} />
        : (
          <>
            <div className="metrics">
              <Metric label={t("Messages delivered this month")} value={String(data.total.messages)} />
              <Metric label={t("Cost this month")} value={cost(data.total)} />
            </div>
            <table className="table">
              <thead><tr><th>{t("Day")}</th><th>{t("Messages")}</th><th>{t("Cost")}</th></tr></thead>
              <tbody>
                {data.days.map((d) => (
                  <tr key={d.date}>
                    <td>{new Date(`${d.date}T12:00:00`).toLocaleDateString(locale(), { dateStyle: "medium" })}</td>
                    <td>{d.messages}</td><td>{cost(d)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      <Rates />
    </>
  );
}

/** Prices per delivered message. The clinic enters them from its provider's price list: none are built in. */
function Rates() {
  const { t } = useT();
  const toast = useToast();
  const me = useMe();
  const owner = me?.user.role === "owner";
  const { data, reload } = useApi<Rate[]>("/whatsapp/rates");
  const [form, setForm] = useState({ country: "", category: "marketing", price: "" });
  const [currency, setCurrency] = useState(me?.tenant.currency ?? "USD");
  const [err, setErr] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try { await fn(); toast(t("Saved.")); await reload(); }
    catch (e) { setErr(e instanceof Error ? e.message : t("Could not do that")); }
  };
  return (
    <div style={{ marginTop: 16 }}>
      <div className="card__title">{t("Rates per delivered message")}</div>
      <div className="table__sub">{t("A new or changed rate applies to messages delivered from now on.")}</div>
      {data && data.length > 0 && (
        <table className="table">
          <thead><tr><th>{t("Country")}</th><th>{t("Category")}</th><th>{t("Price")}</th><th /></tr></thead>
          <tbody>
            {data.map((r) => (
              <tr key={r.id}>
                <td>{r.country}</td><td>{t(CATEGORIES[r.category] ?? r.category)}</td><td>{amount(r.price, r.currency)}</td>
                <td>{owner && <button className="table__btn table__btn--ghost" onClick={() => run(() => api(`/whatsapp/rates/${r.id}`, { method: "DELETE" }))}>{t("Remove")}</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {owner && (
        <form onSubmit={(e) => { e.preventDefault(); run(() => api("/whatsapp/rates", { method: "PUT", body: JSON.stringify({ ...form, currency }) })); }}
          style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end" }}>
          <label className="field">{t("Country code (FR, BE…)")}<input className="input" value={form.country} maxLength={2} required pattern="[A-Za-z]{2}" onChange={(e) => setForm({ ...form, country: e.target.value })} /></label>
          <label className="field">{t("Category")}
            <select className="input" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
              {Object.entries(CATEGORIES).map(([k, v]) => <option key={k} value={k}>{t(v)}</option>)}
            </select>
          </label>
          <label className="field">{t("Price")}<input className="input" type="number" min="0" max="100" step="0.000001" required value={form.price} onChange={(e) => setForm({ ...form, price: e.target.value })} /></label>
          <label className="field">{t("Currency")}
            <select className="input" value={currency} onChange={(e) => setCurrency(e.target.value)}>
              {["USD", "EUR", "GBP", "CHF", "CAD"].map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </label>
          <button className="table__btn" type="submit">{t("Save rate")}</button>
        </form>
      )}
      {err && <div className="form-error" role="alert">{err}</div>}
    </div>
  );
}
