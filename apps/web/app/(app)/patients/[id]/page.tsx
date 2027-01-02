"use client";
import { use, useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { useCan } from "@/components/me";
import { PermissionLink } from "@/components/permission";
import { Crumb, Empty, ErrorState, Loading, Modal } from "@/components/ui";
import { useToast } from "@/components/toast";
import { locale, T, useT } from "@/lib/i18n";

type Appt = { id: string; service: string; start_at: string; status: string; booking_channel: string | null };
type Ev = {
  id: number; type: string; at: string | null; actor: string | null; outreach: string | null; channel: string | null;
  message_id: string | null; text: string | null; sentiment: string | null; outcome: string | null; reason: string | null;
  service: string | null; visit_at: string | null; fields: string[]; consent_on: string[]; consent_off: string[];
  via: string | null; to: string | null; demo: boolean;
};
type Data = {
  patient: { id: string; name: string; anonymised: boolean; phone: string | null; email: string | null; sms_opted_out: boolean; email_opted_out: boolean };
  appointments: Appt[]; events: Ev[];
};

const TITLES: Record<string, string> = {
  sent: T("Message sent"), delivered: T("Message delivered"), delivery_failed: T("Message not delivered"), not_confirmed: T("Not confirmed, may have arrived"),
  send_failed: T("Send failed"), blocked: T("Not sent"), help_text_sent: T("Help text sent"), reply: T("Reply received"),
  call_done: T("Call completed"), call_attempt: T("Called, no answer"), skip: T("Skipped"), opt_out: T("Opted out"),
  opt_in: T("Opted back in"), do_not_contact: T("Do not contact changed"), record_added: T("Client added"),
  record_changed: T("Client details changed"), booked: T("Booking"), booking_changed: T("Booking changed"),
  booking_cancelled: T("Booking cancelled"), no_show: T("Did not come"), visit: T("Visit"),
  booking_channel_set: T("Booking channel set"), sentiment_corrected: T("Reply sentiment corrected"),
  anonymised: T("Patient anonymised"),
};
const CHANNELS: Record<string, string> = {
  sms: T("Text message"), email: T("Email"), call: T("Call"), whatsapp: "WhatsApp", wa_promo: T("WhatsApp offers"), in_person: T("In person"),
};
const BOOKING_CHANNELS: Record<string, string> = {
  whatsapp: "WhatsApp", telephone: T("Telephone"), planity: "Planity", unknown: T("Unknown"),
};
const SENTIMENTS: Record<string, string> = { positive: T("Positive"), neutral: T("Neutral"), negative: T("Negative") };
const STATUSES: Record<string, string> = {
  booked: T("Booked"), closed: T("Visited"), no_show: T("Did not come"), cancelled: T("Cancelled"), other: T("Other"),
};
const OUTCOMES: Record<string, string> = {
  reached: T("Reached"), left_voicemail: T("Left a voicemail"), booked: T("Booked"), declined: T("Declined"),
  flagged: T("Flagged for the next visit"), no_answer: T("No answer"), wrong_number: T("Wrong number"),
  not_interested: T("Not interested"), other: T("Other"),
};
const FIELDS: Record<string, string> = {
  first_name: T("First name"), last_name: T("Last name"), email: T("Email"), phone: T("Phone"), gender: T("Gender"),
  status: T("Attended / status"), start_at: T("Visit date"), booked_at: T("Booked on"), price: T("Price"),
  service_name: T("Service"), service_category: T("Service category"), provider_name: T("Staff member"),
  booking_channel: T("Booking channel"),
};

export default function PatientPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { t, mt } = useT();
  const toast = useToast();
  const { data, error, loading, reload } = useApi<Data>(`/patients/${id}/timeline`);
  const [busy, setBusy] = useState(false);
  const [erasing, setErasing] = useState(false);
  const can = useCan();
  const mayAnonymise = can("patients.anonymise");
  const mayEdit = can("messages.send");

  const save = async (path: string, body: object) => {
    setBusy(true);
    try {
      await api(`/patients/${id}/${path}`, { method: "PUT", body: JSON.stringify(body) });
      toast(t("Saved."));
      await reload();
    } catch (e) {
      toast(e instanceof Error ? e.message : t("Could not do that"));
    }
    setBusy(false);
  };

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return loading ? <Loading rows={4} height={60} /> : null;
  const { patient, appointments, events } = data;
  const date = (iso: string | null) =>
    iso ? new Date(iso).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" }) : t("Date unknown");
  const named = (map: Record<string, string>, key: string) => (map[key] ? t(map[key]) : key);

  const detail = (e: Ev) => {
    const parts: string[] = [];
    if (e.demo) parts.push(t("Demo mode: sent to the demo contact, not to the patient"));
    if (e.channel) parts.push(named(CHANNELS, e.channel));
    if (e.outcome) parts.push(named(OUTCOMES, e.outcome));
    if (e.reason) parts.push(named(OUTCOMES, e.reason));
    if (e.service) parts.push(e.service);
    if (e.visit_at && (e.type === "booked" || e.type === "booking_cancelled" || e.type === "booking_changed"))
      parts.push(t("Appointment on {date}", { date: date(e.visit_at) }));
    if (e.fields.length) parts.push(e.fields.map((f) => named(FIELDS, f)).join(", "));
    if (e.consent_on.length) parts.push(t("Consent given: {channels}", { channels: e.consent_on.map((c) => named(CHANNELS, c)).join(", ") }));
    if (e.consent_off.length) parts.push(t("Consent withdrawn: {channels}", { channels: e.consent_off.map((c) => named(CHANNELS, c)).join(", ") }));
    if (e.type === "booking_channel_set" && e.to) parts.push(named(BOOKING_CHANNELS, e.to));
    if (e.type === "sentiment_corrected" && e.to) parts.push(named(SENTIMENTS, e.to));
    if (e.via === "file") parts.push(t("From a file"));
    if (e.actor) parts.push(e.actor);
    return parts.join(" · ");
  };

  return (
    <>
      <Crumb items={[t("Patient"), patient.anonymised ? t("Anonymised patient") : patient.name]} />
      <h1>{patient.anonymised ? t("Anonymised patient") : patient.name}</h1>
      <div className="sub">
        {[patient.phone, patient.email, patient.sms_opted_out ? t("Opted out of texts") : null,
          patient.email_opted_out ? t("Opted out of email") : null].filter(Boolean).join(" · ")}
        {!patient.anonymised && <>{(patient.phone || patient.email) && " · "}<PermissionLink patientId={id} onChanged={reload} /></>}
      </div>

      {can("patients.export") && !patient.anonymised && (
        <a className="table__btn table__btn--ghost" style={{ textDecoration: "none" }} href={`/api/patients/${id}/data`}>{t("Download data")}</a>
      )}{" "}
      {mayAnonymise && !patient.anonymised && (
        <button className="table__btn table__btn--ghost" onClick={() => setErasing(true)}>{t("Anonymise patient…")}</button>
      )}
      {erasing && <Anonymise id={id} name={patient.name} onClose={() => setErasing(false)}
        onDone={async () => { setErasing(false); toast(t("Patient anonymised")); await reload(); }} />}

      {appointments.length > 0 && (
        <table className="table">
          <thead>
            <tr><th>{t("Service")}</th><th>{t("Visit date")}</th><th>{t("Attended / status")}</th><th>{t("Booking channel")}</th></tr>
          </thead>
          <tbody>
            {appointments.map((a) => (
              <tr key={a.id}>
                <td>{a.service || "—"}</td>
                <td>{date(a.start_at)}</td>
                <td>{named(STATUSES, a.status)}</td>
                <td>
                  <select value={a.booking_channel ?? ""} disabled={busy || !mayEdit} aria-label={t("Booking channel")}
                    onChange={(e) => save(`appointments/${a.id}/booking-channel`, { channel: e.target.value })}>
                    {!a.booking_channel && <option value="">{t("Not set")}</option>}
                    {Object.entries(BOOKING_CHANNELS).map(([k, v]) => <option key={k} value={k}>{t(v)}</option>)}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h2>{t("History")}</h2>
      {events.length === 0 ? <Empty title={t("Nothing recorded yet")} /> : (
        <table className="table">
          <tbody>
            {events.map((e) => (
              <tr key={e.id}>
                <td style={{ whiteSpace: "nowrap", verticalAlign: "top" }}>{date(e.at)}</td>
                <td>
                  <div className="table__name">{named(TITLES, e.type)}</div>
                  <div className="table__sub">{detail(e)}</div>
                  {e.text && <div>{mt(e.text)}</div>}
                </td>
                <td style={{ verticalAlign: "top" }}>
                  {e.type === "reply" && e.message_id && (
                    <select value={e.sentiment ?? ""} disabled={busy || !mayEdit} aria-label={t("Sentiment")}
                      onChange={(x) => save(`replies/${e.message_id}/sentiment`, { sentiment: x.target.value })}>
                      {!e.sentiment && <option value="">{t("Not set")}</option>}
                      {Object.entries(SENTIMENTS).map(([k, v]) => <option key={k} value={k}>{t(v)}</option>)}
                    </select>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

type Contact = { id: string; name: string; email: string | null; phone: string | null };
type Plan = { patient: Contact; records: (Contact & { suggested: boolean })[] };

/** The confirmation step: says what goes, what stays and which other records are involved. */
function Anonymise({ id, name, onClose, onDone }: { id: string; name: string; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const { data, error } = useApi<Plan>(`/patients/${id}/anonymise`);
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [changed, setChanged] = useState<Record<string, boolean>>({});
  const ticked = (r: Plan["records"][number]) => changed[r.id] ?? r.suggested;
  const contact = (r: Contact) => [r.email, r.phone].filter(Boolean).join(" · ") || t("No email or phone");
  const run = async () => {
    setBusy(true); setErr(null);
    const include = (data?.records ?? []).filter(ticked).map((r) => r.id);
    try { await post(`/patients/${id}/anonymise`, { confirm: true, include }); onDone(); }
    catch (e) { setErr(e instanceof Error ? e.message : t("Could not do that")); setBusy(false); }
  };
  return (
    <Modal title={t("Anonymise {name}?", { name })} onClose={onClose}>
      <p>{t("Name, email, phone, message texts and notes are removed for good, and this person can no longer be contacted. Visit dates, services and amounts stay, so reports do not change.")}</p>
      <p><strong>{t("This cannot be undone.")}</strong></p>
      {data && data.records.length > 0 && (
        <>
          <p>{t("This record: {contact}", { contact: contact(data.patient) })}</p>
          <p><strong>{t("Other records share this email or phone. Tick only those that are the same person.")}</strong></p>
          {data.records.map((r) => (
            <label className="upload__consent" key={r.id}>
              <input type="checkbox" checked={ticked(r)} onChange={(e) => setChanged((c) => ({ ...c, [r.id]: e.target.checked }))} />
              <span><strong>{r.name}</strong><br />{contact(r)}</span>
            </label>
          ))}
          <hr />
        </>
      )}
      <label className="upload__consent">
        <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />
        <span>{t("I understand this cannot be undone")}</span>
      </label>
      {(err || error) && <div className="form-error" role="alert">{err || error}</div>}
      <div className="modal__actions">
        <button type="button" className="conn__btn" onClick={onClose}>{t("Cancel")}</button>
        <button type="button" className="conn__btn conn__btn--primary" disabled={!sure || busy || !data} onClick={run}>{t("Anonymise")}</button>
      </div>
    </Modal>
  );
}
