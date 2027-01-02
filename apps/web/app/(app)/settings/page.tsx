"use client";
import { useEffect, useState } from "react";
import { api, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { useCan, useMe } from "@/components/me";
import { ErrorState, Loading, SectionHead } from "@/components/ui";
import { T, useT } from "@/lib/i18n";
import { useRegion } from "@/lib/region";
import { timeZones } from "@/lib/timezones";

type S = {
  name: string; location: string; timezone: string; sms_from_number: string | null; hipaa_baa_signed_on: string | null;
  dormant_days: number; attribution_days: number; today_digest_size: number; max_messages_per_patient_per_7d: number;
  booking_url: string; review_url: string; limits: Record<string, [number, number]>;
  demo_mode: boolean; demo_phone: string; demo_email: string; quiet_hours_off: boolean; quiet_hours_switch: boolean; language: "en" | "fr"; currency: string; industry: "medspa" | "aesthetic";
};

const RULES: { key: keyof S; label: string; help: string }[] = [
  { key: "dormant_days", label: T("Dormant after (days)"), help: T("A patient with no visit for this long, and no booking, is dormant. Patients with a longer usual gap become dormant later.") },
  { key: "attribution_days", label: T("Count bookings made within (days)"), help: T("A booking made this many days after a message or call is credited to it, unless an appointment was already on file. Changing this recalculates Reports.") },
  { key: "today_digest_size", label: T("Patients in Today"), help: T("How many patients the Today list holds. Each day it keeps patients nobody has contacted yet and fills the empty places with the next highest scores.") },
  { key: "max_messages_per_patient_per_7d", label: T("Messages for each patient in 7 days"), help: T("A hard limit. The system never sends more, even if staff approve. Messages sent together from one card count as one.") },
];

export default function SettingsPage() {
  const { t, tx } = useT();
  const eu = useRegion() === "eu";
  const { data, error, loading, reload } = useApi<S>("/settings");
  const me = useMe();
  const isOwner = useCan()("settings.manage");
  const [f, setF] = useState<S | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  useEffect(() => { if (data) setF(data); }, [data]);

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!f) return <Loading rows={3} height={140} />;

  const set = <K extends keyof S>(k: K, v: S[K]) => setF({ ...f, [k]: v });
  const dirty = JSON.stringify(f) !== JSON.stringify(data);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      const out = await api<S>("/settings", { method: "PUT", body: JSON.stringify({ ...f, sms_from_number: f.sms_from_number || null, hipaa_baa_signed_on: f.hipaa_baa_signed_on || null }) });
      setF(out); await reload();
      window.dispatchEvent(new Event("avishkar:me-changed"));  // update the demo-mode banner
      toast(out.quiet_hours_off !== data?.quiet_hours_off
        ? (out.quiet_hours_off ? t("Quiet hours are off. Texts can go at any hour.") : t("Quiet hours are on again (9:00 to 21:00)."))
        : out.demo_mode !== data?.demo_mode
        ? (out.demo_mode ? t("Demo mode is on. Messages now go only to the demo contacts.") : t("Demo mode is off. Messages go to patients again."))
        : t("Settings saved. Rule changes apply at the next daily run."));
    } catch (x) { setErr(x instanceof Error ? x.message : t("Could not save")); }
    setBusy(false);
  };

  const input = (label: string, key: keyof S, extra: React.InputHTMLAttributes<HTMLInputElement> = {}, help?: string) => (
    <label className="field">{label}
      <input className="input" disabled={!isOwner} value={(f[key] as string | number | null) ?? ""} {...extra}
        onChange={(e) => set(key, (extra.type === "number" ? Number(e.target.value) : e.target.value) as never)} />
      {help && <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>{help}</span>}
    </label>
  );

  return (
    <>
      <SectionHead title={t("General")} sub={t("Clinic details, messaging, demo and test switches, and the rules that decide who needs a message.")} />

      <form onSubmit={save}>
        <div className="report-row" style={{ alignItems: "start" }}>
          <div className="card">
            <div className="card__title">{t("Clinic")}</div>
            {input(t("Clinic name"), "name", { required: true, maxLength: 200 })}
            {input(t("Location"), "location", { maxLength: 200 }, t("Shown in the email footer."))}
            <label className="field">{t("Time zone")}
              <input className="input" list="zones" disabled={!isOwner} value={f.timezone} onChange={(e) => set("timezone", e.target.value)} required />
              <datalist id="zones">{timeZones(f.timezone).map((z) => <option key={z} value={z} />)}</datalist>
              <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
                {t("Every time zone is in the list: type a city or a region to find it. Text messages go out only between 9:00 and 21:00 in this time zone.")}
              </span>
            </label>
            <label className="field">{t("Currency")}
              <select className="input" disabled={!isOwner} value={f.currency} onChange={(e) => set("currency", e.target.value)}>
                {["USD", "EUR", "GBP", "CHF", "CAD"].map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              <span className="table__sub">{t("The currency of your prices and sales. Amounts are relabelled, not converted.")}</span>
            </label>
            <label className="field">{t("Kind of practice")}
              <select className="input" disabled={!isOwner} value={f.industry} onChange={(e) => set("industry", e.target.value as S["industry"])}>
                <option value="medspa">{t("Med spa")}</option>
                <option value="aesthetic">{t("Aesthetic practice")}</option>
              </select>
              <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
                {t("Sets the starting assumptions of the estimated recovery value on Dormant patients, such as how often patients usually come back. Your own results replace them over time.")}
              </span>
            </label>
            <label className="field">{t("Message language")}
              <select className="input" disabled={!isOwner} value={f.language} onChange={(e) => set("language", e.target.value as S["language"])}>
                <option value="en">English</option>
                <option value="fr">Français</option>
              </select>
              <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
                {t("The language of texts and emails sent to patients. It does not change the language of this screen: use EN | FR at the top for that.")}
              </span>
            </label>

            <div className={`demo-box${f.demo_mode ? " demo-box--on" : ""}`}>
              <label className="demo-switch">
                <input type="checkbox" role="switch" disabled={!isOwner} checked={f.demo_mode}
                  onChange={(e) => set("demo_mode", e.target.checked)} aria-describedby="demo-help" />
                <span className="demo-switch__track" aria-hidden="true"><span className="demo-switch__thumb" /></span>
                <span className="demo-switch__label">{t("Demo mode")}</span>
              </label>
              <p id="demo-help" className="demo-box__help">
                {tx("For demos and testing. When on, <b>every</b> text and email goes to the demo contacts below instead of the patient, starting with “[Demo · patient name]”. No patient is contacted. A text you send back from the demo phone counts as that patient's reply.", { b: (s) => <strong>{s}</strong> })}
              </p>
              {input(t("Demo phone (with country code)"), "demo_phone", { placeholder: "+14805550100", inputMode: "tel", autoComplete: "tel" },
                t("Texts go here. Leave empty to block texts while demo mode is on."))}
              {input(t("Demo email"), "demo_email", { placeholder: "you@yourclinic.com", type: "email", autoComplete: "email" },
                t("Emails go here. Leave empty to block emails while demo mode is on."))}
              {f.demo_mode && !f.demo_phone && !f.demo_email && (
                <div className="form-error" role="alert">{t("Add a demo phone or a demo email to turn demo mode on.")}</div>
              )}
            </div>

            {f.quiet_hours_switch && (
              <div className={`demo-box${f.quiet_hours_off ? " demo-box--on" : ""}`}>
                <label className="demo-switch">
                  <input type="checkbox" role="switch" disabled={!isOwner} checked={f.quiet_hours_off}
                    onChange={(e) => set("quiet_hours_off", e.target.checked)} aria-describedby="quiet-help" />
                  <span className="demo-switch__track" aria-hidden="true"><span className="demo-switch__thumb" /></span>
                  <span className="demo-switch__label">{t("Turn off quiet hours (test only)")}</span>
                </label>
                <p id="quiet-help" className="demo-box__help">
                  {tx("Normally texts wait until 9:00 in the morning if you send after 21:00. When this is on, texts go out at any hour. <b>Use it only for tests.</b> With Demo mode off, real patients can get a text at night. Turn it off before real use.", { b: (s) => <strong>{s}</strong> })}
                </p>
              </div>
            )}
          </div>

          <div className="card">
            <div className="card__title">{t("Messaging and compliance")}</div>
            {eu
              ? input(t("SMS sender"), "sms_from_number", { placeholder: "Clinique" }, t("The sender name patients see: 3 to 11 letters or digits. Each text then ends with a link to unsubscribe. Patients cannot reply."))
              : input(t("SMS sender number"), "sms_from_number", { placeholder: "+16025550100" }, t("The Twilio number for this clinic, with country code. Replies to this number come back to this clinic."))}
            {input(t("Booking link"), "booking_url", { placeholder: "https://…", type: "url" }, t("Optional. Some messages include it. Must start with https://"))}
            {input(t("Review link"), "review_url", { placeholder: "https://g.page/r/…", type: "url" }, t("Optional. Your Google review link. When it is set, loyal patients get a review request a few days after a visit. Must start with https://"))}
            {!eu && input(t("HIPAA BAA signed on"), "hipaa_baa_signed_on", { type: "date" }, t("Shown on the Connections page."))}
          </div>
        </div>

        <h3 className="h3">{t("Rules")}</h3>
        <div className="card">
          <div className="metrics" style={{ marginBottom: 0 }}>
            {RULES.map((r) => {
              const [lo, hi] = f.limits[r.key as string];
              return (
                <div key={r.key as string}>
                  {input(t(r.label), r.key, { type: "number", min: lo, max: hi, required: true }, `${t(r.help)} (${t("{lo} to {hi}", { lo, hi })})`)}
                </div>
              );
            })}
          </div>
        </div>

        {err && <div className="form-error" role="alert">{err}</div>}
        {isOwner && (
          <div style={{ marginTop: 20, display: "flex", gap: 8 }}>
            <button className="cta-btn" disabled={busy || !dirty}>{busy ? t("Saving…") : t("Save settings")}</button>
            {dirty && <button type="button" className="conn__btn" onClick={() => { setF(data); setErr(null); }}>{t("Discard changes")}</button>}
          </div>
        )}
      </form>
    </>
  );
}
