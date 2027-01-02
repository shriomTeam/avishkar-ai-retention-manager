"use client";
// Import a client file in two steps: read it and show which column we matched to which field (staff can change any
// of them), then import with the columns staff confirmed. Used on Settings > Data import, Dormant patients, Nurture
// and the "Any other file" card on Connections. Every import is written to the import log.
import { useState } from "react";
import { api } from "@/lib/api";
import { Metric, Modal } from "@/components/ui";
import { T, useT } from "@/lib/i18n";

type Field = { key: string; label: string; group: string; required?: boolean };
export type Preview = {
  sheet: string; sheets: { name: string; rows: number; score: number }[]; header_row: number; headers: string[];
  samples: string[][]; rows: number; mapping: Record<string, string | null>; mapping_source: "saved" | "ai" | "rules";
  fields: Field[]; contact_keys: string[]; consent_keys: string[]; ai_asked: boolean; ai_columns: { header: string; looks_like: string }[];
};
type Details = {
  rows?: number; clients: number; new_clients?: number; updated_clients?: number; visits: number; skipped: number;
  services: number; new_services: number; journeys: number; drafts?: number; today?: number; dormant?: number; at_risk?: number;
  consent?: Record<string, { yes: number; no: number }>;
};
/** What the client-list upload (/connections/csv/csv) answers, in the shape of the result panel. */
type ListAnswer = {
  stats: Record<string, number>; skipped: string[]; nurture?: Record<string, number>; segments?: Record<string, number>;
};
const fromList = (r: ListAnswer): Result => ({
  log_id: "", skipped: r.skipped ?? [],
  details: {
    clients: r.stats.clients ?? 0, visits: r.stats.appointments ?? 0, skipped: r.stats.skipped ?? 0,
    services: r.nurture?.services ?? 0, new_services: r.nurture?.new_services ?? 0, journeys: r.nurture?.journeys ?? 0,
    drafts: r.nurture?.drafts, dormant: r.segments?.dormant, at_risk: r.segments?.at_risk,
  },
});
type Result = { details: Details; skipped: string[]; log_id: string };

export const FIELD_LABEL: Record<string, string> = {
  full_name: T("Client name"), first_name: T("First name"), last_name: T("Last name"), email: T("Email"), phone: T("Phone"),
  client_id: T("Client ID"), gender: T("Gender"), service: T("Service"), category: T("Service category"),
  visit_date: T("Visit date"), visit_time: T("Visit time"), status: T("Attended / status"), price: T("Price"),
  duration: T("Service duration (minutes)"), provider: T("Staff member"), booked_date: T("Booked on"),
  booking_channel: T("Booking channel"), sms_opt_in: T("SMS consent"), email_opt_in: T("Email consent"),
  whatsapp_opt_in: T("WhatsApp consent"),
};
const GROUPS: [string, string, string][] = [
  ["client", T("Client"), T("At least one of name, email or phone is required. Email or phone is needed to send anything.")],
  ["visit", T("Visit"), T("Service and visit date are required.")],
  ["consent", T("Consent"), T("At least one consent column is required. WhatsApp messages need the WhatsApp consent column.")],
];
const SOURCE_TEXT: Record<Preview["mapping_source"], string> = {
  ai: T("The AI matched the columns. It got the column names and the kind of value in them (date, email, text), never a client's details. Check them below."),
  saved: T("Same columns as your last import: the same choices are used. Check them below."),
  rules: T("Columns matched by their names. Check them below."),
};

export const UPLOAD_NOTE = T("Export your appointments from your booking software (Planity, Fresha, Zenoti or a spreadsheet) as Excel or CSV, in French or English. One file fills Dormant patients, At-risk patients, Nurture and your services. Rows are matched by client ID, email or phone, so the same file can be imported again.");

export function ImportWizard({ onDone, onClose }: { onDone?: () => void; onClose?: () => void }) {
  const { t, ts } = useT();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string | null>>({});
  const [edited, setEdited] = useState(false);
  const [consent, setConsent] = useState(false);
  const [noConsentColumn, setNoConsentColumn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [inputKey, setInputKey] = useState(0);
  // visits: one row per appointment, columns matched below. clients: one row per client (name, contact, last visit),
  // read by its column names, as before: it fills Dormant and At-risk, but Nurture needs visits to plan reminders.
  const [kind, setKind] = useState<"visits" | "clients">("visits");

  const reset = () => { setFile(null); setPreview(null); setResult(null); setErr(null); setEdited(false); setConsent(false); setNoConsentColumn(false); setInputKey((k) => k + 1); };
  const load = async (f: File, sheet?: string) => {
    setBusy(true); setErr(null);
    const fd = new FormData();
    fd.append("file", f);
    if (sheet) fd.append("sheet", sheet);
    try {
      const p = await api<Preview>("/imports/preview", { method: "POST", body: fd });
      setPreview(p); setMapping(p.mapping); setEdited(false);
      setKind(!p.mapping.service && p.contact_keys.some((k) => p.mapping[k]) ? "clients" : "visits");
    }
    catch (x) { setErr(x instanceof Error ? ts(x.message) : t("Upload failed")); setPreview(null); }
    finally { setBusy(false); }
  };
  const choose = (key: string, header: string | null) => {
    // A column holds one field: choosing it here takes it away from the field that had it.
    const next = Object.fromEntries(Object.entries(mapping).map(([k, v]) => [k, header && v === header ? null : v]));
    setMapping({ ...next, [key]: header });
    setEdited(true);
  };
  const submitList = async () => {
    if (!file) return;
    setBusy(true); setErr(null);
    const fd = new FormData();
    fd.append("file", file); fd.append("entity", "client"); fd.append("consent", String(consent)); fd.append("page", "data_import");
    try { setResult(fromList(await api<ListAnswer>("/connections/csv/csv", { method: "POST", body: fd }))); onDone?.(); }
    catch (x) { setErr(x instanceof Error ? ts(x.message) : t("Import failed")); }
    finally { setBusy(false); }
  };
  const submit = async () => {
    if (!file || !preview) return;
    if (kind === "clients") return submitList();
    setBusy(true); setErr(null);
    const fd = new FormData();
    fd.append("file", file); fd.append("sheet", preview.sheet); fd.append("mapping", JSON.stringify(mapping));
    fd.append("consent", String(consent)); fd.append("no_consent_column", String(noConsentColumn && !hasConsent));
    fd.append("mapping_source", preview.mapping_source); fd.append("edited", String(edited));
    fd.append("ai_asked", String(preview.ai_asked)); fd.append("ai_columns", JSON.stringify(preview.ai_columns));
    try { setResult(await api<Result>("/imports", { method: "POST", body: fd })); onDone?.(); }
    catch (x) { setErr(x instanceof Error ? ts(x.message) : t("Import failed")); }
    finally { setBusy(false); }
  };

  const sample = (h: string | null) => {
    const i = preview && h ? preview.headers.indexOf(h) : -1;
    return i < 0 || !preview ? "" : [...new Set(preview.samples.map((r) => r[i]).filter(Boolean))].slice(0, 2).join(" · ");
  };
  const hasContact = !!preview?.contact_keys.some((k) => mapping[k]);
  const hasConsent = !!preview?.consent_keys.some((k) => mapping[k]);
  const missing = kind === "clients" ? [!hasContact && t("client name, email or phone")].filter(Boolean) as string[] : [
    !hasContact && t("client name, email or phone"),
    !mapping.service && t("Service"),
    !mapping.visit_date && t("Visit date"),
    !hasConsent && !noConsentColumn && t("a consent column"),
  ].filter(Boolean) as string[];
  const used = new Set(Object.values(mapping).filter(Boolean));
  const unused = preview ? preview.headers.filter((h) => !used.has(h)) : [];

  if (result) {
    const d = result.details;
    return (
      <div aria-live="polite">
        <div className="upload__done"><i className="ti ti-circle-check" aria-hidden="true" /> {t("Import finished")}</div>
        <div className="imp__result">
          {d.rows != null && <Metric label={t("Rows read")} value={String(d.rows)} />}
          <Metric label={t("Clients")} value={String(d.clients)} delta={d.new_clients != null ? t("{new} new · {old} updated", { new: d.new_clients, old: d.updated_clients ?? 0 }) : null} />
          <Metric label={t("Visits")} value={String(d.visits)} />
          <Metric label={t("Services")} value={String(d.services)} delta={d.new_services ? t("{n} new", { n: d.new_services }) : null} />
        </div>
        <ul className="imp__facts">
          {d.skipped > 0 && <li>{t("{n} rows skipped", { n: d.skipped })}</li>}
          {d.dormant != null && <li>{t("Dormant patients: {n}", { n: d.dormant })} · {t("At-risk patients: {n}", { n: d.at_risk ?? 0 })}</li>}
          {d.journeys > 0 && <li>{t("Nurture: {n} treatment cycles", { n: d.journeys })}{d.drafts ? ` · ${t("{n} drafts to approve", { n: d.drafts })}` : ""}</li>}
          {d.consent && hasConsent && <li>{t("Consent in the file: SMS {sms}, email {email}, WhatsApp {wa}", { sms: d.consent.sms.yes, email: d.consent.email.yes, wa: d.consent.whatsapp.yes })}</li>}
          {d.new_services > 0 && <li>{t("{n} new services: check their rebooking intervals on the Services page.", { n: d.new_services })}</li>}
        </ul>
        {result.skipped.length > 0 && (
          <details className="imp__skipped"><summary>{t("Rows skipped")}</summary><ul>{result.skipped.map((s) => <li key={s}>{ts(s)}</li>)}</ul></details>
        )}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={reset}>{t("Import another file")}</button>
          {onClose && <button type="button" className="conn__btn conn__btn--primary" onClick={onClose}>{t("Done")}</button>}
        </div>
      </div>
    );
  }

  return (
    <div>
      <label className="field">{t("CSV or Excel file")}
        <input key={inputKey} className="input" type="file" accept=".xlsx,.xlsm,.csv,.tsv,.txt,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          onChange={(e) => { const f = e.target.files?.[0] ?? null; setFile(f); setResult(null); setPreview(null); if (f) void load(f); }} />
      </label>
      {busy && !preview && <div className="table__sub" role="status">{t("Reading the file…")}</div>}
      {preview && (
        <>
          {preview.sheets.length > 1 && (
            <label className="field">{t("Sheet")}
              <select className="input" value={preview.sheet} onChange={(e) => file && load(file, e.target.value)}>
                {preview.sheets.filter((s) => s.rows > 0).map((s) => <option key={s.name} value={s.name}>{s.name} ({t("{n} rows", { n: s.rows })})</option>)}
              </select>
            </label>
          )}
          {kind === "visits" && <div className={`imp__source imp__source--${preview.mapping_source}`}>
            <i className={`ti ${preview.mapping_source === "ai" ? "ti-sparkles" : preview.mapping_source === "saved" ? "ti-history" : "ti-columns"}`} aria-hidden="true" />{" "}
            {t(SOURCE_TEXT[preview.mapping_source])}{" "}
            {t("{n} rows in '{sheet}', header on row {row}.", { n: preview.rows, sheet: preview.sheet, row: preview.header_row })}
          </div>}
          <fieldset className="imp__kind">
            <legend className="imp__title">{t("What is in this file?")}</legend>
            <label className={`imp__kind-opt${kind === "visits" ? " imp__kind-opt--on" : ""}`}>
              <input type="radio" name="imp-kind" checked={kind === "visits"} onChange={() => setKind("visits")} />
              <span><b>{t("Visits")}</b> {t("One row per appointment, with the service and the date (a Planity or Fresha export). Fills every page, Nurture included.")}</span>
            </label>
            <label className={`imp__kind-opt${kind === "clients" ? " imp__kind-opt--on" : ""}`}>
              <input type="radio" name="imp-kind" checked={kind === "clients"} onChange={() => setKind("clients")} />
              <span><b>{t("A client list")}</b> {t("One row per client, with their last visit date. Fills Dormant and At-risk patients. Nurture needs visits with a service to plan reminders.")}</span>
            </label>
          </fieldset>
          {kind === "clients" ? (
            <div className="imp__list">
              <p className="imp__note" style={{ marginTop: 0 }}>{t("Columns are found by their names, in French or English: name, email, phone, last visit, number of visits, total spent, and consent (SMS, email, WhatsApp).")}</p>
              <label className="upload__consent">
                <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                <span>{t("These clients agreed to receive texts and emails from the clinic (for example the reminder box in the booking software). Known clients keep what they had.")}</span>
              </label>
            </div>
          ) : <>
          <div className="imp__map">
            {GROUPS.map(([g, label, help]) => (
              <fieldset key={g} className="imp__group">
                <legend className="imp__title">{t(label)} <span className="imp__help">{t(help)}</span></legend>
                {preview.fields.filter((f) => f.group === g).map((f) => {
                  const need = f.required || (g === "client" && !hasContact && preview.contact_keys.includes(f.key)) || (g === "consent" && !hasConsent && !noConsentColumn);
                  return (
                    <label key={f.key} className={`imp__row${need && !mapping[f.key] ? " imp__row--need" : ""}`}>
                      <span>{t(FIELD_LABEL[f.key] ?? f.label)}{f.required ? <span className="imp__req" aria-label={t("required")}> *</span> : null}</span>
                      <select className="input" value={mapping[f.key] ?? ""} onChange={(e) => choose(f.key, e.target.value || null)}>
                        <option value="">{t("— not in the file —")}</option>
                        {preview.headers.map((h) => <option key={h} value={h}>{h}{used.has(h) && mapping[f.key] !== h ? ` (${t("used")})` : ""}</option>)}
                      </select>
                      <span className="table__sub imp__clip" title={sample(mapping[f.key])}>{sample(mapping[f.key])}</span>
                    </label>
                  );
                })}
              </fieldset>
            ))}
          </div>
          {unused.length > 0 && <div className="table__sub imp__unused">{t("Columns not imported: {list}", { list: unused.join(", ") })}</div>}
          {!hasConsent && (
            <div className="imp__consent">
              <label className="upload__consent">
                <input type="checkbox" checked={noConsentColumn} onChange={(e) => { setNoConsentColumn(e.target.checked); if (!e.target.checked) setConsent(false); }} />
                <span>{t("This file has no consent column (Planity exports have none). New clients then get a call from the front desk, and nobody gets WhatsApp messages until the file has a WhatsApp consent column.")}</span>
              </label>
              {noConsentColumn && (
                <label className="upload__consent">
                  <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                  <span>{t("These clients agreed to receive texts and emails from the clinic (for example the reminder box in the booking software). Known clients keep what they had.")}</span>
                </label>
              )}
            </div>
          )}
          </>}
          {missing.length > 0 && <div className="form-error" role="status">{t("Still needed: {list}", { list: missing.join(", ") })}</div>}
        </>
      )}
      {err && <div className="form-error" role="alert">{err}</div>}
      <div className="modal__actions">
        {onClose && <button type="button" className="conn__btn" onClick={onClose} disabled={busy}>{t("Cancel")}</button>}
        <button type="button" className="conn__btn conn__btn--primary" disabled={busy || !preview || missing.length > 0} onClick={submit}>
          {busy && preview ? t("Importing…") : t("Import")}
        </button>
      </div>
    </div>
  );
}

/** The import in a dialog, for the pages that are not Settings > Data import. */
export function DataImportModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  return (
    <Modal wide title={t("Import a client file")} sub={t(UPLOAD_NOTE)} onClose={onClose}>
      <ImportWizard onDone={onDone} onClose={onClose} />
    </Modal>
  );
}
