"use client";
// The one client-file upload, used on Settings > Connections, Dormant patients and Nurture. The API saves the
// clients and visits once and then brings every page up to date (dormant labels, Nurture cycles).
import { useState } from "react";
import { api } from "@/lib/api";
import { Modal } from "@/components/ui";
import { T, useT } from "@/lib/i18n";

const ENTITY_LABEL: Record<string, string> = { auto: T("Detect automatically (recommended)"), client: T("Clients"), appointment: T("Appointments"), sale: T("Sales / invoices") };
/** Counts in the import result, named by the API in English. */
const STAT_LABEL: Record<string, string> = {
  clients: T("clients"), appointments: T("appointments"), sales: T("sales"), placeholder_clients: T("clients without details"),
  packages: T("packages"), staff: T("team members"), services: T("services"), inventory: T("stock items"),
};
const HIDDEN = new Set(["skipped", "consent_confirmed", "anonymised_skipped", "do_not_contact"]);

type Result = {
  stats: Record<string, number>; skipped: string[]; read_by?: "columns" | "matching"; ai_helped?: boolean;
  nurture?: { services: number; new_services: number; journeys: number; drafts?: number };
  segments?: Record<string, number>; today?: number;
};

export const UPLOAD_HELP = T("One file is enough for every page: a visits export that includes the client details (Planity, Fresha or any booking software), or a client list with a last visit column. It fills Dormant patients, At-risk patients and Nurture. Rows are matched by client ID, email or phone, so the same file can be imported again. French and English files both work.");

export function CsvUpload({ provider = "csv", entities = [], onDone, onClose }: { provider?: string; entities?: string[]; onDone: () => void; onClose?: () => void }) {
  const { t, ts } = useT();
  const [entity, setEntity] = useState("auto");
  const [file, setFile] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [inputKey, setInputKey] = useState(0);  // a new key empties the file field
  const another = () => { setResult(null); setFile(null); setErr(null); setInputKey((k) => k + 1); };
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setBusy(true); setErr(null); setResult(null);
    const fd = new FormData();
    fd.append("entity", entity); fd.append("file", file); fd.append("consent", String(consent));
    try { setResult(await api<Result>(`/connections/csv/${provider}`, { method: "POST", body: fd })); onDone(); }
    catch (x) { setErr(x instanceof Error ? ts(x.message) : t("Upload failed")); }
    finally { setBusy(false); }
  };
  const saved = result ? Object.entries(result.stats).filter(([k, v]) => !HIDDEN.has(k) && v)
    .map(([k, v]) => `${v} ${STAT_LABEL[k] ? t(STAT_LABEL[k]) : k.replace(/_/g, " ")}`).join(", ") : "";
  return (
    <form onSubmit={submit}>
      {entities.length > 0 && (
        <label className="field">{t("What is in the file")}<select className="input" value={entity} onChange={(e) => setEntity(e.target.value)}>
          {["auto", ...entities].map((x) => <option key={x} value={x}>{ENTITY_LABEL[x] ? t(ENTITY_LABEL[x]) : x}</option>)}
        </select></label>
      )}
      <label className="field">{t("CSV or Excel file")}<input key={inputKey} className="input" type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setResult(null); }} required /></label>
      <label className="upload__consent">
        <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        <span>{t("These clients agreed to receive messages from the clinic (for example the reminder box in the booking software, or the client file opt-in). Without this, new clients get a call from the front desk instead of texts and emails.")} {t("This does not cover WhatsApp: add a column named WhatsApp consent, with yes or no, to the file.")}</span>
      </label>
      {err && <div className="form-error" role="alert">{err}</div>}
      {result && (
        <div className="upload__result" aria-live="polite">
          <div className="upload__done"><i className="ti ti-circle-check" aria-hidden="true" /> {t("Import finished")}</div>
          <div>{t("Imported: {what}", { what: saved || t("nothing") })}{result.stats.skipped ? ` · ${t("{n} rows skipped", { n: result.stats.skipped })}` : ""}</div>
          {result.segments && <div>{t("Dormant patients: {n}", { n: result.segments.dormant ?? 0 })} · {t("At-risk patients: {n}", { n: result.segments.at_risk ?? 0 })}</div>}
          {result.today ? <div>{t("Today: {n} dormant patients to contact, as drafts to approve", { n: result.today })}</div> : null}
          {result.nurture && result.nurture.journeys > 0 && (
            <div>{t("Nurture: {n} clients in a cycle", { n: result.nurture.journeys })}
              {result.nurture.drafts ? ` · ${t("{n} drafts to approve", { n: result.nurture.drafts })}` : ""}
              {result.nurture.new_services > 0 ? ` · ${t("{n} new services: check their intervals in Nurture", { n: result.nurture.new_services })}` : ""}</div>
          )}
          {result.read_by === "matching" && <div className="upload__note">{t("The column names were unusual, so the columns were matched by their content.")}</div>}
          {result.ai_helped && <div className="upload__note">{t("The AI helped match the columns. It got the column names and the kind of value in them (date, email, text), never a client's details.")}</div>}
          {result.stats.anonymised_skipped ? <div className="upload__note">{t("Left out because the person was anonymised: {n}", { n: result.stats.anonymised_skipped })}</div> : null}
          {result.stats.do_not_contact ? <div className="upload__note">{t("Imported as do not contact, because the email or phone belonged to an anonymised patient: {n}", { n: result.stats.do_not_contact })}</div> : null}
          {result.stats.consent_confirmed ? <div className="upload__note">{t("Consent recorded for {n} new clients.", { n: result.stats.consent_confirmed })}</div> : null}
          {result.skipped.length > 0 && <ul className="upload__skipped">{result.skipped.map((s) => <li key={s}>{ts(s)}</li>)}</ul>}
        </div>
      )}
      {result ? (  // finished: the file is saved, so the window offers to close or to start over, not to import again
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={another}>{t("Import another file")}</button>
          {onClose && <button type="button" className="conn__btn conn__btn--primary" onClick={onClose}>{t("Done")}</button>}
        </div>
      ) : (
        <div className="modal__actions">
          {onClose && <button type="button" className="conn__btn" onClick={onClose} disabled={busy}>{t("Close")}</button>}
          <button className="conn__btn conn__btn--primary" disabled={busy || !file}>{busy ? t("Importing…") : t("Import")}</button>
        </div>
      )}
    </form>
  );
}

/** The upload in a dialog, for the pages that have no Connections card (Dormant patients, Nurture). */
export function ClientFileModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  return (
    <Modal title={t("Upload a CSV or Excel export")} sub={t(UPLOAD_HELP)} onClose={onClose}>
      <CsvUpload onDone={onDone} onClose={onClose} />
    </Modal>
  );
}
