"use client";
// Settings > Data import: upload a client file with the column matching, and the log of every file uploaded
// (here, on the Services page, on Connections, Dormant patients and Nurture).
import { useState } from "react";
import { useApi } from "@/lib/api";
import { useCan } from "@/components/me";
import { Empty, ErrorState, Loading, Modal, SectionHead } from "@/components/ui";
import { FIELD_LABEL, ImportWizard, UPLOAD_NOTE } from "@/components/data-import";
import { locale, T, useT } from "@/lib/i18n";

type Log = {
  id: string; kind: "clients" | "services" | "platform"; page: string; filename: string; file_bytes: number; sheet: string;
  status: "done" | "failed"; error: string; rows_read: number; stats: Record<string, unknown>; mapping_source: string;
  ai_asked: boolean; consent_confirmed: boolean; no_consent_column: boolean; skipped_count: number; duration_ms: number;
  created_by: string; created_at: string;
};
type Detail = Log & { header_row: number | null; headers: string[]; mapping: Record<string, string>; ai_columns: { header: string; looks_like: string }[]; skipped: string[] };

const KIND: Record<string, string> = { clients: T("Clients and visits"), services: T("Services"), platform: T("Platform export") };
const PAGE: Record<string, string> = { data_import: T("Data import"), services: T("Services page"), connections: T("Connections") };
const SOURCE: Record<string, string> = { rules: T("By column names"), saved: T("Same as last time"), ai: T("AI, from column names"), staff: T("Chosen by staff"), preset: T("Platform preset") };
const SERVICE_FIELD: Record<string, string> = {
  name: T("Service name"), category: T("Category"), duration_minutes: T("Duration (minutes)"), price: T("Price"),
  interval_days: T("Rebook after (days)"), family: T("Reminder group"), is_addon: T("Add-on"), enabled: T("Active"),
};

const n = (v: unknown) => (typeof v === "number" ? v : 0);
const when = (iso: string) => new Date(iso).toLocaleString(locale(), { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

export default function DataImportPage() {
  const { t } = useT();
  const can = useCan();
  const allowed = can("data.import");
  const { data, error, loading, reload } = useApi<{ imports: Log[] }>(allowed ? "/imports" : null);
  const [open, setOpen] = useState<string | null>(null);

  if (!allowed) return <Empty title={t("Your role cannot import files.")} text={t("Ask the account owner to import the client file.")} />;
  return (
    <>
      <SectionHead title={t("Data import")} sub={t(UPLOAD_NOTE)} />
      <div className="card imp__card">
        <ImportWizard onDone={() => void reload()} />
      </div>

      <h3 className="imp__h3">{t("Import history")}</h3>
      <div className="sub" style={{ marginTop: 0 }}>{t("Every file uploaded, done or failed: what was read from it and what was saved. No client's details are kept here, only counts and column names.")}</div>
      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={44} /> : !data?.imports.length ? (
        <Empty title={t("No file imported yet")} text={t("Your first import will appear here.")} />
      ) : (
        <div className="table-wrap">
          <table className="table imp__table">
            <thead><tr><th>{t("When")}</th><th>{t("File")}</th><th>{t("Result")}</th><th>{t("Clients")}</th><th>{t("Visits")}</th><th>{t("Services")}</th><th>{t("Skipped")}</th><th /></tr></thead>
            <tbody>
              {data.imports.map((l) => (
                <tr key={l.id}>
                  <td><div>{when(l.created_at)}</div><div className="table__sub">{l.created_by}</div></td>
                  <td><div className="table__name imp__clip" title={l.filename}>{l.filename || "–"}</div><div className="table__sub">{t(KIND[l.kind] ?? l.kind)} · {t(PAGE[l.page] ?? l.page)}</div></td>
                  <td>{l.status === "done" ? <span className="risk-pill badge--growth">{t("Done")}</span>
                    : <span className="risk-pill badge--critical" title={l.error}>{t("Failed")}</span>}</td>
                  <td>{l.kind === "services" ? "–" : <>{n(l.stats.clients)}{l.stats.new_clients != null && <div className="table__sub">{t("{n} new", { n: n(l.stats.new_clients) })}</div>}</>}</td>
                  <td>{l.kind === "services" ? "–" : n(l.stats.visits ?? l.stats.appointments)}</td>
                  <td>{n(l.stats.services ?? l.stats.nurture_services)}{n(l.stats.new_services ?? l.stats.nurture_new_services) > 0 && <div className="table__sub">{t("{n} new", { n: n(l.stats.new_services ?? l.stats.nurture_new_services) })}</div>}</td>
                  <td>{n(l.stats.skipped) || l.skipped_count || "–"}</td>
                  <td><button className="table__btn table__btn--ghost" onClick={() => setOpen(l.id)}>{t("Details")}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && <LogDetail id={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function LogDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const { t, ts } = useT();
  const { data, error, loading } = useApi<Detail>(`/imports/${id}`);
  const s = data?.stats ?? {};
  const consent = s.consent as Record<string, { yes: number; no: number }> | undefined;
  const label = (k: string) => t((data?.kind === "services" ? SERVICE_FIELD[k] : FIELD_LABEL[k]) ?? k);
  const facts: [string, string | number][] = data ? ([
    [t("Status"), data.status === "done" ? t("Done") : t("Failed")],
    [t("Uploaded on"), t(PAGE[data.page] ?? data.page)],
    [t("Sheet"), data.sheet ? `${data.sheet}${data.header_row ? ` · ${t("header on row {row}", { row: data.header_row })}` : ""}` : "–"],
    [t("Rows read"), data.rows_read],
    [t("Columns matched"), t(SOURCE[data.mapping_source] ?? data.mapping_source) || "–"],
    ...(data.kind !== "services" ? [
      [t("Clients"), s.clients != null ? t("{total} ({new} new, {old} updated)", { total: n(s.clients), new: n(s.new_clients), old: n(s.updated_clients) }) : "–"],
      [t("With email / with phone"), s.with_email != null ? `${n(s.with_email)} / ${n(s.with_phone)}` : "–"],
      [t("Visits"), n(s.visits ?? s.appointments)],
      [t("Nurture: treatment cycles"), n(s.journeys ?? s.nurture_journeys)],
      [t("Drafts to approve"), n(s.drafts ?? s.nurture_drafts)],
      [t("Dormant / at risk after the import"), `${n(s.dormant)} / ${n(s.at_risk)}`],
    ] as [string, string | number][] : [
      [t("Read from"), s.read_from === "visits" ? t("A visits export") : t("A list of services")],
      [t("Updated services"), n(s.updated_services)],
      [t("Kept as set by staff"), n(s.kept_services)],
    ] as [string, string | number][]),
    [t("Services"), t("{total} ({new} new)", { total: n(s.services ?? s.nurture_services), new: n(s.new_services ?? s.nurture_new_services) })],
    [t("Rows skipped"), n(s.skipped) || data.skipped.length],
    [t("Consent"), data.no_consent_column ? t("No consent column in the file") : consent ? t("SMS {sms}, email {email}, WhatsApp {wa} said yes", { sms: consent.sms.yes, email: consent.email.yes, wa: consent.whatsapp.yes }) : "–"],
    [t("Clients agreed to texts and emails"), data.consent_confirmed ? t("Yes, confirmed by staff") : t("No")],
    [t("Time taken"), `${(data.duration_ms / 1000).toFixed(1)} s`],
  ] as [string, string | number][]) : [];

  return (
    <Modal title={data?.filename || t("Import")} sub={data ? `${when(data.created_at)} · ${data.created_by}` : undefined} onClose={onClose}>
      {error ? <div className="form-error">{error}</div> : loading || !data ? <Loading rows={3} height={40} /> : (
        <div className="imp__detail">
          {data.error && <div className="form-error">{ts(data.error)}</div>}
          <dl className="imp__facts-grid">{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
          {Object.keys(data.mapping).length > 0 && (
            <>
              <h4>{t("Which column went where")}</h4>
              <table className="table imp__table"><tbody>
                {Object.entries(data.mapping).map(([k, h]) => <tr key={k}><td>{label(k)}</td><td><code>{h}</code></td></tr>)}
              </tbody></table>
            </>
          )}
          {data.headers.length > 0 && (
            <p className="table__sub">{t("Columns in the file: {list}", { list: data.headers.join(", ") })}</p>
          )}
          <h4>{t("What the AI was given")}</h4>
          {data.ai_asked && data.ai_columns.length ? (
            <>
              <p className="table__sub">{t("Only these column names and the kind of value in each. No cell of the file was sent.")}</p>
              <p className="table__sub">{data.ai_columns.map((c) => `${c.header} (${c.looks_like})`).join(", ")}</p>
            </>
          ) : <p className="table__sub">{t("Nothing to match the columns: the AI was not asked for this file.")}</p>}
          {n(s.ai_intervals ?? s.nurture_ai_intervals) > 0 && (
            <p className="table__sub">{t("The names and categories of the new services, to suggest how many days until a client should come back. Nothing about a client.")}</p>
          )}
          {data.skipped.length > 0 && (
            <details className="imp__skipped"><summary>{t("Rows skipped")}</summary><ul>{data.skipped.map((x) => <li key={x}>{ts(x)}</li>)}</ul></details>
          )}
        </div>
      )}
      <div className="modal__actions"><button className="conn__btn" onClick={onClose}>{t("Close")}</button></div>
    </Modal>
  );
}
