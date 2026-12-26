"use client";
import { useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { useCan } from "@/components/me";
import { useToast } from "@/components/toast";
import { ErrorState, Loading, Modal } from "@/components/ui";
import { T, locale, useT } from "@/lib/i18n";

type Channel = { address: boolean; allowed: boolean; opted_out_at: string | null };
type Consent = {
  name: string; sms: Channel; email: Channel; do_not_contact: "clinic_flag" | "erasure" | null;
  history: { at: string; channel: "sms" | "email"; granted: boolean; source: string; by: string }[];
};

const SOURCES: Record<string, string> = {
  zenoti: T("Zenoti sync"), reply: T("The patient's text"), link: T("The patient's unsubscribe link"),
  provider: T("The patient's email program"), staff: T("Recorded by staff"), staff_confirmed: T("Confirmed by staff at import"),
  existing: T("Before the history started (source unknown)"), opt_out_list: T("The clinic's opt-out list"),
};

/** A small link that opens what one patient allows, how that came to be, and the ways to stop messages. */
export function PermissionLink({ patientId }: { patientId: string }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="linklike" style={{ background: "none", border: 0, padding: 0, textDecoration: "underline", cursor: "pointer", fontSize: 12, color: "inherit", opacity: 0.75 }}
        onClick={() => setOpen(true)}>{t("Permission")}</button>
      {open && <PermissionModal patientId={patientId} onClose={() => setOpen(false)} />}
    </>
  );
}

function PermissionModal({ patientId, onClose }: { patientId: string; onClose: () => void }) {
  const { t } = useT();
  const can = useCan();
  const toast = useToast();
  const { data, error, reload } = useApi<Consent>(`/patients/${patientId}/consent`);
  const [busy, setBusy] = useState(false);
  const day = (iso: string) => new Date(iso).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric" });

  const act = async (question: string, fn: () => Promise<unknown>) => {
    if (!confirm(question)) return;
    setBusy(true);
    try { await fn(); toast(t("Saved")); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
    setBusy(false);
  };
  const state = (c: Channel) =>
    c.opted_out_at ? t("Stopped by the patient on {date}", { date: day(c.opted_out_at) })
      : !c.address ? t("No address") : c.allowed ? t("Allowed") : t("No permission");
  const stop = (channel: "sms" | "email") => act(
    t("Record that this patient wants no more of these messages? Only the patient can turn them back on."),
    () => post(`/patients/${patientId}/opt-out`, { channel }));

  return (
    <Modal title={t("Permission")} sub={data?.name} onClose={onClose}>
      {error ? <ErrorState message={error} onRetry={reload} /> : !data ? <Loading rows={3} height={32} /> : (
        <>
          {(["sms", "email"] as const).map((ch) => (
            <div key={ch} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginTop: 12 }}>
              <div><strong>{ch === "sms" ? t("Text") : t("Email")}</strong><div style={{ fontSize: 13 }}>{state(data[ch])}</div></div>
              {can("dnc.set") && data[ch].address && !data[ch].opted_out_at && (
                <button type="button" className="conn__btn" disabled={busy} onClick={() => stop(ch)}>{ch === "sms" ? t("Stop texts") : t("Stop emails")}</button>
              )}
            </div>
          ))}
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginTop: 12 }}>
            <div><strong>{t("Do not contact")}</strong><div style={{ fontSize: 13 }}>{data.do_not_contact ? t("On: the clinic sends nothing to this patient") : t("Off")}</div></div>
            {!data.do_not_contact && can("dnc.set") && (
              <button type="button" className="conn__btn" disabled={busy}
                onClick={() => act(t("Mark this patient as do not contact?"), () => post(`/patients/${patientId}/suppression`, {}))}>{t("Turn on")}</button>
            )}
            {data.do_not_contact === "clinic_flag" && can("dnc.lift") && (
              <button type="button" className="conn__btn" disabled={busy}
                onClick={() => act(t("Allow the clinic to contact this patient again?"), () => api(`/patients/${patientId}/suppression`, { method: "DELETE" }))}>{t("Turn off")}</button>
            )}
          </div>
          {can("patients.data") && <PatientData patientId={patientId} name={data.name} />}
          <h3 style={{ fontSize: 14, marginTop: 20 }}>{t("History")}</h3>
          <div style={{ maxHeight: 220, overflow: "auto", fontSize: 13 }}>
            {data.history.length === 0 && <div>{t("Nothing recorded yet")}</div>}
            {data.history.map((h, i) => (
              <div key={i} style={{ padding: "6px 0", borderTop: "1px solid rgba(128,128,128,.25)" }}>
                {day(h.at)} · {h.channel === "sms" ? t("Text") : t("Email")} · {h.granted ? t("Allowed") : t("Stopped")}
                <div style={{ opacity: 0.75 }}>{SOURCES[h.source] ? t(SOURCES[h.source]) : t("Import ({name})", { name: h.source })}{h.by ? ` · ${h.by}` : ""}</div>
              </div>
            ))}
          </div>
        </>
      )}
      <div className="modal__actions"><button type="button" className="conn__btn" onClick={onClose}>{t("Close")}</button></div>
    </Modal>
  );
}

const plain = (s: string) => s.trim().replace(/\s+/g, " ").toLowerCase();

/** The patient's own requests: a copy of everything, or deletion. Owners only; the server checks. */
function PatientData({ patientId, name }: { patientId: string; name: string }) {
  const { t } = useT();
  const toast = useToast();
  const [asking, setAsking] = useState(false);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const erase = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const r = await post<{ same_contact: { name: string }[] }>(`/privacy/patients/${patientId}/erase`, { confirm_name: typed });
      if (r.same_contact.length) {
        alert(t("Deleted. These records use the same phone or email, so check them too: {names}", { names: r.same_contact.map((x) => x.name).join(", ") }));
      }
      window.location.reload();
    } catch (x) { toast(x instanceof Error ? x.message : t("Something went wrong"), true); setBusy(false); }
  };
  return (
    <div style={{ marginTop: 20 }}>
      <h3 style={{ fontSize: 14 }}>{t("Patient requests")}</h3>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
        <a className="conn__btn" href={`/api/privacy/patients/${patientId}/data`} download>{t("Download data")}</a>
        <button type="button" className="conn__btn" onClick={() => setAsking(true)}>{t("Delete data")}</button>
      </div>
      {asking && (
        <form onSubmit={erase} style={{ marginTop: 10, fontSize: 13 }}>
          <p>{t("This removes the name, phone, email and message texts. Visits and amounts stay without a name. You cannot undo it.")}</p>
          <label className="field">{t("Type {name} to delete", { name })}
            <input className="input" value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus />
          </label>
          <button type="submit" className="conn__btn" disabled={busy || plain(typed) !== plain(name)}>{t("Delete for ever")}</button>
        </form>
      )}
    </div>
  );
}
