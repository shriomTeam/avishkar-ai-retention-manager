"use client";
import { useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { AdminShell } from "@/components/admin-shell";
import { useToast } from "@/components/toast";
import { Empty, ErrorState, Loading, Modal } from "@/components/ui";

type Provider = "mock" | "twilio" | "meta";
type MetaApp = { app_id: string; name: string; on_server: boolean; secret_saved: boolean; verify_token: string | null; updated_by: string; updated_at: string | null };
type Clinic = {
  id: string; name: string; provider: Provider; number: string | null; problem: string | null; messages_ready: number; messages_waiting: number;
  meta: { account_ref: string; sender_ref: string; number: string | null; verified_name: string | null; quality: string | null; connected_by: string | null; token_saved: boolean; token_expires_at: string | null; token_ends_soon: boolean } | null;
};
type Overview = { app: MetaApp | null; webhook_url: string; webhook_public: boolean; webhook_fields: string[]; api_version: string; scopes: string[]; clinics: Clinic[] };

const PROVIDER: Record<Provider, string> = { mock: "Test mode (nothing is delivered)", twilio: "Twilio", meta: "Meta" };
const small = { fontSize: 13, color: "var(--av-text-muted)" } as const;
const message = (e: unknown, other: string) => (e instanceof Error ? e.message : other);

export default function WhatsAppAdminPage() {
  return <AdminShell><WhatsApp /></AdminShell>;
}

function WhatsApp() {
  const { data, error, loading, reload } = useApi<Overview>("/admin/whatsapp");
  const [clinic, setClinic] = useState<Clinic | null>(null);
  const [testing, setTesting] = useState<Clinic | null>(null);
  const toast = useToast();
  const done = (text: string) => { setClinic(null); setTesting(null); toast(text); void reload(); };

  return (
    <section className="page page--active" style={{ margin: "0 auto" }}>
      <h1 className="h1">WhatsApp</h1>
      <div className="sub">The keys for Meta&apos;s WhatsApp API, and which provider each clinic sends through. Keys are stored encrypted and are never shown again.</div>
      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={3} height={80} /> : data && (
        <>
          <h2 className="h2" style={{ marginTop: 24 }}>1. Meta app</h2>
          {data.app?.on_server
            ? <p style={small}>App <strong>{data.app.app_id}</strong> is set in the server&apos;s settings (META_APP_ID, META_APP_SECRET, META_WEBHOOK_VERIFY_TOKEN). Change it there.</p>
            : <AppForm data={data} onSaved={() => { toast("Meta app saved."); void reload(); }} />}
          {data.app && <><h2 className="h2" style={{ marginTop: 24 }}>2. Incoming messages</h2><Webhook data={data} app={data.app} /></>}
          <h2 className="h2" style={{ marginTop: 24 }}>{data.app ? "3. " : "2. "}Clinics</h2>
          {data.clinics.length === 0 ? <Empty title="No clinics yet" text="Create a clinic first." /> : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Clinic</th><th>Sends through</th><th>Number</th><th>Approved</th><th></th></tr></thead>
                <tbody>
                  {data.clinics.map((c) => (
                    <tr key={c.id}>
                      <td><div className="table__name">{c.name}</div>
                        {c.problem && <div style={{ fontSize: 13, color: "var(--badge-critical)" }} role="alert">{c.problem}</div>}
                        {!c.problem && c.provider === "meta" && c.meta?.token_ends_soon && <div style={{ fontSize: 13, color: "var(--badge-high)" }}>The access token ends {new Date(c.meta.token_expires_at!).toLocaleString()}</div>}
                      </td>
                      <td style={{ fontSize: 13 }}>{c.provider === "mock" ? "Test mode" : PROVIDER[c.provider]}</td>
                      <td style={{ fontSize: 13 }}>{c.number ?? <span className="table__sub">not connected</span>}
                        {c.provider === "meta" && c.meta?.verified_name && <div className="table__sub">{c.meta.verified_name}</div>}</td>
                      <td style={{ fontSize: 13 }}>{c.messages_ready}{c.messages_waiting > 0 && <div className="table__sub">{c.messages_waiting} waiting for Meta</div>}</td>
                      <td><div style={{ display: "flex", gap: 6, flexWrap: "wrap", justifyContent: "flex-end" }}>
                        {c.provider === "meta" && <button className="table__btn table__btn--ghost" onClick={() => setTesting(c)} aria-label={`Send a test message for ${c.name}`}>Send test</button>}
                        <button className="table__btn table__btn--ghost" onClick={() => setClinic(c)} aria-label={`Set up WhatsApp for ${c.name}`}>Set up</button>
                      </div></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {clinic && data && <ClinicModal clinic={clinic} hasApp={!!data.app} scopes={data.scopes} onClose={() => setClinic(null)} onDone={done} />}
      {testing && <TestModal clinic={testing} onClose={() => setTesting(null)} onDone={done} />}
    </section>
  );
}

function AppForm({ data, onSaved }: { data: Overview; onSaved: () => void }) {
  const [id, setId] = useState(data.app?.app_id ?? "");
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { await api("/admin/whatsapp/app", { method: "PUT", body: JSON.stringify({ app_id: id, app_secret: secret }) }); setSecret(""); onSaved(); }
    catch (x) { setErr(message(x, "Could not save")); }
    setBusy(false);
  };

  return (
    <form onSubmit={save} style={{ maxWidth: 560 }} autoComplete="off">
      <p style={small}>One app for all clinics. Copy both values from the app at developers.facebook.com: App settings &gt; Basic. {data.app && <>Now connected: <strong>{data.app.name || data.app.app_id}</strong>.</>}</p>
      <label className="field">App ID<input className="input" value={id} onChange={(e) => setId(e.target.value)} inputMode="numeric" required maxLength={64} /></label>
      <label className="field">App secret<input className="input" type="password" autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)}
        required={!data.app?.secret_saved} placeholder={data.app?.secret_saved ? "Saved. Leave empty to keep it" : ""} maxLength={200} /></label>
      {err && <div className="form-error" role="alert">{err}</div>}
      <div className="modal__actions" style={{ justifyContent: "flex-start" }}>
        <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? "Checking with Meta…" : "Check and save"}</button>
      </div>
    </form>
  );
}

function Webhook({ data, app }: { data: Overview; app: MetaApp }) {
  const toast = useToast();
  const copy = async (text: string) => { try { await navigator.clipboard.writeText(text); toast("Copied."); } catch { toast("Copy failed. Select the text instead."); } };
  const line = (label: string, value: string) => (
    <label className="field">{label}
      <span style={{ display: "flex", gap: 8 }}>
        <input className="input" readOnly value={value} onFocus={(e) => e.target.select()} style={{ flex: 1 }} />
        <button type="button" className="conn__btn" onClick={() => copy(value)} aria-label={`Copy: ${label}`}>Copy</button>
      </span>
    </label>
  );
  return (
    <div style={{ maxWidth: 560 }}>
      <p style={small}>The Meta app has one callback URL, for all sites: enter the US site&apos;s in WhatsApp &gt; Configuration &gt; Webhook. Each site then points the accounts it connects at itself, so replies, STOP and receipts stay in its region.</p>
      {!data.webhook_public && <p style={{ fontSize: 13, color: "var(--badge-critical)" }} role="alert">This server has no public https address, so Meta cannot reach it. Sending works; replies, STOP and receipts do not.</p>}
      {line("Callback URL", data.webhook_url)}
      {app.verify_token ? line("Verify token", app.verify_token) : <p style={small}>The verify token is META_WEBHOOK_VERIFY_TOKEN in the server&apos;s settings.</p>}
      <p style={small}>Then subscribe to: {data.webhook_fields.join(", ")}.</p>
    </div>
  );
}

function ClinicModal({ clinic, hasApp, scopes, onClose, onDone }: { clinic: Clinic; hasApp: boolean; scopes: string[]; onClose: () => void; onDone: (text: string) => void }) {
  const [provider, setProvider] = useState<Provider>(clinic.provider);
  const [f, setF] = useState({ account_ref: clinic.meta?.account_ref ?? "", sender_ref: clinic.meta?.sender_ref ?? "", token: "", pin: "" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const path = `/admin/whatsapp/clinics/${clinic.id}`;
  const moving = provider !== clinic.provider;

  const run = async (call: () => Promise<unknown>, text: string) => {
    setBusy(true); setErr(null);
    try { await call(); onDone(text); } catch (x) { setErr(message(x, "Could not save")); setBusy(false); }
  };
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    if (provider === "meta") void run(() => api(`${path}/meta`, { method: "PUT", body: JSON.stringify(f) }), `${clinic.name} sends through Meta.`);
    else void run(() => api(`${path}/provider`, { method: "PUT", body: JSON.stringify({ provider }) }), `${clinic.name}: provider changed.`);
  };
  const forget = () => {
    if (confirm(`Delete the saved Meta keys of ${clinic.name}? WhatsApp through Meta stops for this clinic.`))
      void run(() => api(path, { method: "DELETE" }), "Keys deleted.");
  };

  return (
    <Modal title={`WhatsApp for ${clinic.name}`} sub="Choose the provider, then enter the clinic's keys for it." onClose={onClose}>
      <form onSubmit={save} autoComplete="off">
        <label className="field">Provider
          <select className="input" value={provider} onChange={(e) => setProvider(e.target.value as Provider)}>
            {(Object.keys(PROVIDER) as Provider[]).map((p) => <option key={p} value={p}>{PROVIDER[p]}</option>)}
          </select>
        </label>
        {provider === "meta" && (hasApp ? <>
          {clinic.meta?.connected_by && <p style={small}>Connected by {clinic.meta.connected_by}. Saving here replaces that connection; the clinic can no longer disconnect it by itself.</p>}
          <p style={small}>Copy both IDs from the Meta app: WhatsApp &gt; API Setup.</p>
          <label className="field">WhatsApp Business Account ID<input className="input" value={f.account_ref} onChange={(e) => setF({ ...f, account_ref: e.target.value })} inputMode="numeric" required maxLength={64} /></label>
          <label className="field">Phone number ID<input className="input" value={f.sender_ref} onChange={(e) => setF({ ...f, sender_ref: e.target.value })} inputMode="numeric" required maxLength={64} /></label>
          <label className="field">Access token<input className="input" type="password" autoComplete="new-password" value={f.token} onChange={(e) => setF({ ...f, token: e.target.value })}
            required={!clinic.meta?.token_saved} placeholder={clinic.meta?.token_saved ? "Saved. Leave empty to keep it" : ""} maxLength={2000} />
            <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
              Needs {scopes.join(" and ")}. The token on the API Setup page ends within a day; a system user token lasts.</span></label>
          <label className="field">Two-step verification PIN (optional)<input className="input" inputMode="numeric" autoComplete="off" pattern="\d{6}" maxLength={6} value={f.pin}
            onChange={(e) => setF({ ...f, pin: e.target.value.replace(/\D/g, "") })} />
            <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
              Only for a number that is not registered for the Cloud API yet: six digits, which become its PIN.</span></label>
        </> : <p style={small}>Save the Meta app first.</p>)}
        {provider === "twilio" && <p style={small}>Uses the Twilio account of this server. The owner then enters the clinic&apos;s WhatsApp number in Settings &gt; Connections.</p>}
        {moving && <p style={small}>The clinic&apos;s messages are sent to Meta for approval again for the new account. Until then cards do not offer WhatsApp.{clinic.meta && provider !== "meta" && " The Meta keys stay saved, so you can move back."}</p>}
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          {clinic.meta && <button type="button" className="conn__btn" disabled={busy} onClick={forget}>Delete Meta keys</button>}
          <button type="button" className="conn__btn" onClick={onClose}>Cancel</button>
          <button className="conn__btn conn__btn--primary" disabled={busy || (provider === "meta" ? !hasApp : !moving)}>{busy ? "Checking…" : provider === "meta" ? "Check and save" : "Save"}</button>
        </div>
      </form>
    </Modal>
  );
}

function TestModal({ clinic, onClose, onDone }: { clinic: Clinic; onClose: () => void; onDone: (text: string) => void }) {
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { const r = await post<{ sent_to: string; message: string }>(`/admin/whatsapp/clinics/${clinic.id}/test`, { to }); onDone(`Meta took the message "${r.message}" for ${r.sent_to}.`); }
    catch (x) { setErr(message(x, "Could not send")); setBusy(false); }
  };
  return (
    <Modal title="Send a test message" sub={`From ${clinic.number ?? clinic.name}, through Meta.`} onClose={onClose}>
      <form onSubmit={send}>
        <label className="field">Phone number<input className="input" type="tel" value={to} onChange={(e) => setTo(e.target.value)} placeholder="+33612345678" required autoFocus maxLength={32} /></label>
        <p style={small}>Sends a message Meta already approved. With Meta&apos;s test number, add this phone in the Meta app first: WhatsApp &gt; API Setup &gt; To.</p>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>Cancel</button>
          <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? "Sending…" : "Send"}</button>
        </div>
      </form>
    </Modal>
  );
}
