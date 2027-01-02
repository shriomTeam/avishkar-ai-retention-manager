"use client";
// Settings > Data import: upload a client file with the column matching, and the log of every file uploaded
// (here, on the Services page, on Connections, Dormant patients and Nurture).
import { useState } from "react";
import { useApi } from "@/lib/api";
import { useCan } from "@/components/me";
import { Empty, ErrorState, Loading, Metric, Modal, SectionHead } from "@/components/ui";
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
  const services = data?.kind === "services";
  const keys = Object.keys(services ? SERVICE_FIELD : FIELD_LABEL);
  const order = (k: string) => (keys.indexOf(k) + 1 || 99);
  const label = (k: string) => t((services ? SERVICE_FIELD[k] : FIELD_LABEL[k]) ?? k);
  const used = new Set(Object.values(data?.mapping ?? {}));
  const unused = (data?.headers ?? []).filter((h) => !used.has(h));
  const clients = n(s.clients);
  const newServices = n(s.new_services ?? s.nurture_new_services);
  const skipped = n(s.skipped) || (data?.skipped.length ?? 0);
  const clinicAfter = !services && (s.dormant != null || s.journeys != null || s.nurture_journeys != null);

  return (
    <Modal wide title={data?.filename || t("Import")} onClose={onClose}
      sub={data ? `${when(data.created_at)} · ${data.created_by} · ${t(PAGE[data.page] ?? data.page)}` : undefined}
      head={data && (data.status === "done" ? <span className="risk-pill badge--growth">{t("Done")}</span>
        : <span className="risk-pill badge--critical">{t("Failed")}</span>)}>
      {error ? <div className="form-error">{error}</div> : loading || !data ? <Loading rows={3} height={40} /> : (
        <div className="imp__detail">
          {data.error && <div className="form-error imp__error"><i className="ti ti-alert-triangle" aria-hidden="true" /> {ts(data.error)}</div>}

          <section className="imp__sec">
            <h4>{t("Read from the file")}</h4>
            <div className="imp__tiles">
              <Metric label={t("Rows read")} value={String(data.rows_read)} delta={skipped ? t("{n} skipped", { n: skipped }) : null} down={!!skipped} />
              {!services && <Metric label={t("Clients")} value={String(clients)} delta={s.new_clients != null ? t("{new} new · {old} updated", { new: n(s.new_clients), old: n(s.updated_clients) }) : null} />}
              {!services && <Metric label={t("Visits")} value={String(n(s.visits ?? s.appointments))} />}
              <Metric label={t("Services")} value={String(n(s.services ?? s.nurture_services))}
                delta={services ? t("{new} new · {old} updated", { new: newServices, old: n(s.updated_services) }) : newServices ? t("{n} new", { n: newServices }) : null} />
            </div>
          </section>

          {!services && (s.with_email != null || consent || data.no_consent_column) && (
            <section className="imp__sec">
              <h4>{t("Contact details and consent")}</h4>
              <table className="imp__grid">
                <thead><tr><th /><th>{t("Yes")}</th><th>{t("No")}</th><th>{t("Blank")}</th></tr></thead>
                <tbody>
                  {s.with_email != null && <tr><td>{t("Has an email")}</td><td>{n(s.with_email)}</td><td>{clients - n(s.with_email)}</td><td>–</td></tr>}
                  {s.with_phone != null && <tr><td>{t("Has a phone number")}</td><td>{n(s.with_phone)}</td><td>{clients - n(s.with_phone)}</td><td>–</td></tr>}
                  {(["sms", "email", "whatsapp"] as const).map((ch) => {
                    const c = consent?.[ch];
                    const name = { sms: t("SMS consent"), email: t("Email consent"), whatsapp: t("WhatsApp consent") }[ch];
                    return c && (c.yes || c.no) ? <tr key={ch}><td>{name}</td><td>{c.yes}</td><td>{c.no}</td><td>{Math.max(0, clients - c.yes - c.no)}</td></tr>
                      : <tr key={ch} className="imp__none"><td>{name}</td><td colSpan={3}>{t("No column in the file")}</td></tr>;
                  })}
                </tbody>
              </table>
              {data.no_consent_column && <p className="imp__note">{t("Staff said this file has no consent column.")} {data.consent_confirmed ? t("They confirmed new clients agreed to texts and emails.") : t("New clients get calls from the front desk, not texts or emails.")}</p>}
            </section>
          )}

          {clinicAfter && (
            <section className="imp__sec">
              <h4>{t("Your whole clinic after this import")}</h4>
              <p className="imp__note" style={{ marginTop: 0 }}>{t("Totals for all your clients, not only the ones in this file.")}</p>
              <div className="imp__tiles">
                <Metric label={t("Dormant patients")} value={String(n(s.dormant))} />
                <Metric label={t("At-risk patients")} value={String(n(s.at_risk))} />
                <Metric label={t("Nurture: treatment cycles")} value={String(n(s.journeys ?? s.nurture_journeys))} />
                <Metric label={t("Drafts to approve")} value={String(n(s.drafts ?? s.nurture_drafts))} />
              </div>
            </section>
          )}

          {Object.keys(data.mapping).length > 0 && (
            <section className="imp__sec">
              <h4>{t("Which column went where")}</h4>
              <p className="imp__note" style={{ marginTop: 0 }}>
                {data.sheet ? `${t("Sheet")}: ${data.sheet}${data.header_row ? ` · ${t("header on row {row}", { row: data.header_row })}` : ""} · ` : ""}
                {t("Matched")}: {t(SOURCE[data.mapping_source] ?? data.mapping_source)} · {t("Time taken")}: {(data.duration_ms / 1000).toFixed(1)} s
              </p>
              <table className="imp__grid imp__map-table">
                <thead><tr><th>{t("Field")}</th><th>{t("Column in your file")}</th></tr></thead>
                <tbody>{Object.entries(data.mapping).sort(([a], [b]) => order(a) - order(b)).map(([k, h]) => <tr key={k}><td>{label(k)}</td><td><code>{h}</code></td></tr>)}</tbody>
              </table>
              {unused.length > 0 && (
                <div className="imp__chips"><span className="imp__note">{t("Not imported")}:</span>{unused.map((h) => <code key={h}>{h}</code>)}</div>
              )}
            </section>
          )}

          <section className="imp__sec">
            <h4>{t("What the AI was given")}</h4>
            <div className="imp__ai">
              <i className="ti ti-shield-check" aria-hidden="true" />
              <div>
                {data.ai_asked && data.ai_columns.length ? (
                  <>
                    <div>{t("To match the columns: only these column names and the kind of value in each. No cell of the file was sent.")}</div>
                    <div className="imp__chips">{data.ai_columns.map((c) => <code key={c.header}>{c.header} <em>{c.looks_like}</em></code>)}</div>
                  </>
                ) : <div>{t("Nothing to match the columns: the AI was not asked for this file.")}</div>}
                {n(s.ai_intervals ?? s.nurture_ai_intervals) > 0 && (
                  <div className="imp__ai-more">{t("The names and categories of the new services, to suggest how many days until a client should come back. Nothing about a client.")}</div>
                )}
              </div>
            </div>
          </section>

          {data.skipped.length > 0 && (
            <details className="imp__skipped"><summary>{t("Rows skipped")} ({data.skipped.length})</summary><ul>{data.skipped.map((x) => <li key={x}>{ts(x)}</li>)}</ul></details>
          )}
        </div>
      )}
      <div className="modal__actions"><button className="conn__btn" onClick={onClose}>{t("Close")}</button></div>
    </Modal>
  );
}
