"use client";
import { useEffect, useState } from "react";
import { api, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { useMe } from "@/components/me";
import { Crumb, ErrorState, Loading } from "@/components/ui";

type S = {
  name: string; location: string; timezone: string; sms_from_number: string | null; hipaa_baa_signed_on: string | null;
  dormant_days: number; daily_new_actions_limit: number; today_digest_size: number; max_messages_per_patient_per_7d: number;
  booking_url: string; review_url: string; limits: Record<string, [number, number]>;
  demo_mode: boolean; demo_phone: string; demo_email: string; quiet_hours_off: boolean;
};

const ZONES = ["America/New_York", "America/Chicago", "America/Denver", "America/Phoenix", "America/Los_Angeles", "America/Anchorage", "Pacific/Honolulu"];

const RULES: { key: keyof S; label: string; help: string }[] = [
  { key: "dormant_days", label: "Dormant after (days)", help: "A patient with no visit for this long, and no booking, is dormant. Patients with a longer usual gap become dormant later." },
  { key: "daily_new_actions_limit", label: "New actions each day", help: "The most new suggestions the daily run creates. Best ones first." },
  { key: "today_digest_size", label: "Patients in Today", help: "How many cards the Today tab shows. The rest are under Awaiting approval." },
  { key: "max_messages_per_patient_per_7d", label: "Messages for each patient in 7 days", help: "A hard limit. The system never sends more, even if staff approve." },
];

export default function SettingsPage() {
  const { data, error, loading, reload } = useApi<S>("/settings");
  const me = useMe();
  const isOwner = me?.user.role === "owner";
  const [f, setF] = useState<S | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  useEffect(() => { if (data) setF(data); }, [data]);

  if (error) return <section className="page page--active"><ErrorState message={error} onRetry={reload} /></section>;
  if (!f) return <section className="page page--active"><Loading rows={3} height={140} /></section>;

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
        ? (out.quiet_hours_off ? "Quiet hours are off. Texts can go at any hour." : "Quiet hours are on again (9:00 to 21:00).")
        : out.demo_mode !== data?.demo_mode
        ? (out.demo_mode ? "Demo mode is on. Messages now go only to the demo contacts." : "Demo mode is off. Messages go to patients again.")
        : "Settings saved. Rule changes apply at the next daily run.");
    } catch (x) { setErr(x instanceof Error ? x.message : "Could not save"); }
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
    <section className="page page--active">
      <Crumb items={["Workspace", "System", "Settings"]} />
      <h1 className="h1">Settings</h1>
      <div className="sub">{isOwner ? "Clinic details, messaging and the rules that decide who needs a message." : "Only owners can change settings. You can read them here."}</div>

      <form onSubmit={save}>
        <div className="report-row" style={{ alignItems: "start" }}>
          <div className="card">
            <div className="card__title">Clinic</div>
            {input("Clinic name", "name", { required: true, maxLength: 200 })}
            {input("Location", "location", { maxLength: 200 }, "Shown in the email footer.")}
            <label className="field">Time zone
              <input className="input" list="zones" disabled={!isOwner} value={f.timezone} onChange={(e) => set("timezone", e.target.value)} required />
              <datalist id="zones">{ZONES.map((z) => <option key={z} value={z} />)}</datalist>
              <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
                Text messages go out only between 9:00 and 21:00 in this time zone.
              </span>
            </label>

            <div className={`demo-box${f.demo_mode ? " demo-box--on" : ""}`}>
              <label className="demo-switch">
                <input type="checkbox" role="switch" disabled={!isOwner} checked={f.demo_mode}
                  onChange={(e) => set("demo_mode", e.target.checked)} aria-describedby="demo-help" />
                <span className="demo-switch__track" aria-hidden="true"><span className="demo-switch__thumb" /></span>
                <span className="demo-switch__label">Demo mode</span>
              </label>
              <p id="demo-help" className="demo-box__help">
                For demos and testing. When on, <strong>every</strong> text and email goes to the demo contacts below instead of
                the patient, starting with “[Demo · patient name]”. No patient is contacted. A text you send back from the demo
                phone counts as that patient&apos;s reply.
              </p>
              {input("Demo phone (with country code)", "demo_phone", { placeholder: "+14805550100", inputMode: "tel", autoComplete: "tel" },
                "Texts go here. Leave empty to block texts while demo mode is on.")}
              {input("Demo email", "demo_email", { placeholder: "you@yourclinic.com", type: "email", autoComplete: "email" },
                "Emails go here. Leave empty to block emails while demo mode is on.")}
              {f.demo_mode && !f.demo_phone && !f.demo_email && (
                <div className="form-error" role="alert">Add a demo phone or a demo email to turn demo mode on.</div>
              )}
            </div>

            <div className={`demo-box${f.quiet_hours_off ? " demo-box--on" : ""}`}>
              <label className="demo-switch">
                <input type="checkbox" role="switch" disabled={!isOwner} checked={f.quiet_hours_off}
                  onChange={(e) => set("quiet_hours_off", e.target.checked)} aria-describedby="quiet-help" />
                <span className="demo-switch__track" aria-hidden="true"><span className="demo-switch__thumb" /></span>
                <span className="demo-switch__label">Turn off quiet hours (test only)</span>
              </label>
              <p id="quiet-help" className="demo-box__help">
                Normally texts wait until 9:00 in the morning if you send after 21:00. When this is on, texts go out at any hour.
                <strong> Use it only for tests.</strong> With Demo mode off, real patients can get a text at night. Turn it off before real use.
              </p>
            </div>
          </div>

          <div className="card">
            <div className="card__title">Messaging and compliance</div>
            {input("SMS sender number", "sms_from_number", { placeholder: "+16025550100" }, "The Twilio number for this clinic, with country code. Replies to this number come back to this clinic.")}
            {input("Booking link", "booking_url", { placeholder: "https://…", type: "url" }, "Optional. The AI may include it in messages. Must start with https://")}
            {input("Review link", "review_url", { placeholder: "https://g.page/r/…", type: "url" }, "Optional. Your Google review link. When it is set, loyal patients get a review request a few days after a visit. Must start with https://")}
            {input("HIPAA BAA signed on", "hipaa_baa_signed_on", { type: "date" }, "Shown on the Connections page.")}
          </div>
        </div>

        <h2 className="h2">Rules</h2>
        <div className="card">
          <div className="metrics" style={{ marginBottom: 0 }}>
            {RULES.map((r) => {
              const [lo, hi] = f.limits[r.key as string];
              return (
                <div key={r.key as string}>
                  {input(r.label, r.key, { type: "number", min: lo, max: hi, required: true }, `${r.help} (${lo} to ${hi})`)}
                </div>
              );
            })}
          </div>
        </div>

        {err && <div className="form-error" role="alert">{err}</div>}
        {isOwner && (
          <div style={{ marginTop: 20, display: "flex", gap: 8 }}>
            <button className="cta-btn" disabled={busy || !dirty}>{busy ? "Saving…" : "Save settings"}</button>
            {dirty && <button type="button" className="conn__btn" onClick={() => { setF(data); setErr(null); }}>Discard changes</button>}
          </div>
        )}
      </form>
    </section>
  );
}
