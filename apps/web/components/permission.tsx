"use client";
import { useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { useCan } from "@/components/me";
import { useToast } from "@/components/toast";
import { ErrorState, Loading, Modal } from "@/components/ui";
import { T, locale, useT } from "@/lib/i18n";

type Ch = "sms" | "email" | "whatsapp";
type Channel = { address: boolean; allowed: boolean; opted_out_at: string | null; basis?: "own" | "texts" | null; refused?: boolean };  // the last two: WhatsApp only
type Consent = {
  name: string; sms: Channel; email: Channel; whatsapp: Channel | null;  // null: the clinic does not use WhatsApp
  do_not_contact: "clinic_flag" | "erasure" | null;
  history: { at: string; channel: Ch; granted: boolean; source: string; by: string }[];
};

const SOURCES: Record<string, string> = {
  zenoti: T("Zenoti sync"), reply: T("The patient's text"), link: T("The patient's unsubscribe link"),
  provider: T("The patient's email program"), staff: T("Recorded by staff"), staff_confirmed: T("Confirmed by staff at import"),
  existing: T("Before the history started (source unknown)"), opt_out_list: T("The clinic's opt-out list"),
  wa_setting: T("The patient's WhatsApp settings"),
  staff_in_person: T("Recorded by staff: the patient agreed at the clinic"), staff_form: T("Recorded by staff: the patient signed a form"),
  staff_phone: T("Recorded by staff: the patient agreed by phone"), staff_online: T("Recorded by staff: the patient agreed online"),
};
/** Where a patient can say yes to WhatsApp. It is kept with the answer, as proof. */
const HOW = [["in_person", T("At the clinic")], ["form", T("On a signed form")], ["phone", T("By phone")], ["online", T("Online, for example when booking")]] as const;

/** A small link that opens what one patient allows, how that came to be, and the ways to stop messages. */
export function PermissionLink({ patientId, onChanged }: { patientId: string; onChanged?: () => unknown }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="linklike" style={{ background: "none", border: 0, padding: 0, textDecoration: "underline", cursor: "pointer", fontSize: 12, color: "inherit", opacity: 0.75 }}
        onClick={() => setOpen(true)}>{t("Permission")}</button>
      {open && <PermissionModal patientId={patientId} onClose={() => { setOpen(false); onChanged?.(); }} />}
    </>
  );
}

function PermissionModal({ patientId, onClose }: { patientId: string; onClose: () => void }) {
  const { t } = useT();
  const can = useCan();
  const toast = useToast();
  const { data, error, reload } = useApi<Consent>(`/patients/${patientId}/consent`);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [how, setHow] = useState("");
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
      : !c.address ? t("No address") : c.allowed ? (c.basis === "texts" ? t("Allowed, because the patient agreed to texts") : t("Allowed"))
        : c.refused ? t("The patient said no") : c.basis === null ? t("No permission: nobody has recorded that the patient agreed") : t("No permission");
  const label = (ch: Ch) => ch === "sms" ? t("Text") : ch === "email" ? t("Email") : "WhatsApp";
  const stop = (channel: Ch) => act(
    t("Record that this patient wants no more of these messages? Only the patient can turn them back on."),
    () => post(`/patients/${patientId}/opt-out`, { channel }));

  const agreed = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try { await post(`/patients/${patientId}/whatsapp-opt-in`, { how }); toast(t("Saved")); setAsking(false); setHow(""); await reload(); }
    catch (x) { toast(x instanceof Error ? x.message : t("Something went wrong"), true); }
    setBusy(false);
  };

  return (
    <Modal title={t("Permission")} sub={data?.name} onClose={onClose}>
      {error ? <ErrorState message={error} onRetry={reload} /> : !data ? <Loading rows={3} height={32} /> : (
        <>
          {(["sms", "whatsapp", "email"] as const).map((ch) => { const c = data[ch]; return c && (
            <div key={ch} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, marginTop: 12 }}>
              <div><strong>{label(ch)}</strong><div style={{ fontSize: 13 }}>{state(c)}</div></div>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", justifyContent: "flex-end" }}>
                {ch === "whatsapp" && can("messages.send") && c.address && !c.opted_out_at && c.basis !== "own" && !asking && (
                  <button type="button" className="conn__btn" disabled={busy} onClick={() => setAsking(true)}>{t("Patient agreed")}</button>
                )}
                {can("dnc.set") && c.address && !c.opted_out_at && (
                  <button type="button" className="conn__btn" disabled={busy} onClick={() => stop(ch)}>{ch === "sms" ? t("Stop texts") : ch === "email" ? t("Stop emails") : t("Stop WhatsApp")}</button>
                )}
              </div>
            </div>
          ); })}
          {asking && (
            <form onSubmit={agreed} className="state" style={{ marginTop: 12, padding: 16, textAlign: "left" }}>
              <label className="field" style={{ margin: 0 }}>{t("How did the patient agree to WhatsApp messages?")}
                <select className="input" value={how} onChange={(e) => setHow(e.target.value)} required autoFocus>
                  <option value="" disabled>{t("Choose")}</option>
                  {HOW.map(([k, label]) => <option key={k} value={k}>{t(label)}</option>)}
                </select>
              </label>
              <p style={{ fontSize: 13 }}>{t("Record this only when the patient said yes to WhatsApp itself. Your name and the date are kept.")}</p>
              <div style={{ display: "flex", gap: 8 }}>
                <button type="button" className="conn__btn" disabled={busy} onClick={() => setAsking(false)}>{t("Cancel")}</button>
                <button className="conn__btn conn__btn--primary" disabled={busy || !how}>{busy ? t("Saving…") : t("Save")}</button>
              </div>
            </form>
          )}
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
          <h3 style={{ fontSize: 14, marginTop: 20 }}>{t("History")}</h3>
          <div style={{ maxHeight: 220, overflow: "auto", fontSize: 13 }}>
            {data.history.length === 0 && <div>{t("Nothing recorded yet")}</div>}
            {data.history.map((h, i) => (
              <div key={i} style={{ padding: "6px 0", borderTop: "1px solid rgba(128,128,128,.25)" }}>
                {day(h.at)} · {label(h.channel)} · {h.granted ? t("Allowed") : t("Stopped")}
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
