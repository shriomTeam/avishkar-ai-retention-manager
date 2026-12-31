"use client";
import Link from "next/link";
import { useState } from "react";
import { post, useApi, ago } from "@/lib/api";
import { AdminShell } from "@/components/admin-shell";
import { useToast } from "@/components/toast";
import { Empty, ErrorState, Loading, Modal } from "@/components/ui";
import { timeZones } from "@/lib/timezones";
import { useRegion } from "@/lib/region";

type User = { id: string; email: string; name: string; role: string };
type Clinic = {
  id: string; name: string; location: string; timezone: string; sms_from_number: string | null; created_at: string;
  users: User[]; patients: number; in_use: boolean;
  messages: { in_use: number; in_review: number; waiting_cards: number };
  connections: { provider: string; center: string; state: string; last_synced_at: string | null }[];
};

export default function AdminPage() {
  return <AdminShell><Clinics /></AdminShell>;
}

function Clinics() {
  const { data, error, loading, reload } = useApi<Clinic[]>("/admin/clinics");
  const [creating, setCreating] = useState(false);
  const [correcting, setCorrecting] = useState<Clinic | null>(null);
  const toast = useToast();
  const { data: running } = useApi<{ version: string; commit: string }>("/version");

  const signInUrl = typeof window !== "undefined" ? `${window.location.origin}/login` : "/login";

  return (
    <>
        <section className="page page--active" style={{ margin: "0 auto" }}>
          <h1 className="h1">Clinics</h1>
          <div className="sub">Create a clinic and its first owner. The owner then signs in with Google at <strong>{signInUrl}</strong> and starts setup (Connections, Settings, Team). Only the clinic&apos;s owners add people. Each clinic has its own message templates: open them from its row.</div>
          <div className="chips"><button className="chip chip--active" onClick={() => setCreating(true)}>+ Create clinic</button></div>

          {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={3} height={56} /> : !data || data.length === 0 ? (
            <Empty title="No clinics yet" text="Create the first clinic to get started." />
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Clinic</th><th>People</th><th>Patients</th><th>PMS sync</th><th>SMS number</th><th>Message templates</th><th></th></tr></thead>
                <tbody>
                  {data.map((c) => (
                    <tr key={c.id}>
                      <td><div className="table__name">{c.name}</div><div className="table__sub">{c.location || "—"} · {c.timezone}</div></td>
                      <td style={{ fontSize: 13 }}>
                        {c.users.map((u) => <div key={u.id}>{u.email} <span className="table__sub">({u.role})</span></div>)}
                      </td>
                      <td>{c.patients.toLocaleString()}</td>
                      <td style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
                        {c.connections.length === 0 ? "Not connected" : c.connections.map((x) => (
                          <div key={x.provider}>{x.provider}: {x.state === "running" ? "syncing now" : x.state === "ok" ? `ok, ${ago(x.last_synced_at)}` : x.state === "error" ? "error" : "first sync pending"}</div>
                        ))}
                      </td>
                      <td style={{ fontSize: 13 }}>{c.sms_from_number ?? <span className="table__sub">not set</span>}</td>
                      <td style={{ fontSize: 13 }}>
                        <Link href={`/admin/clinics/${c.id}/templates`} aria-label={`Message templates for ${c.name}`}>{c.messages.in_use} in use{c.messages.in_review > 0 && `, ${c.messages.in_review} to approve`}</Link>
                        {c.messages.waiting_cards > 0 && <div className="table__sub">{c.messages.waiting_cards} patient {c.messages.waiting_cards === 1 ? "card has" : "cards have"} no message</div>}
                      </td>
                      <td>{!c.in_use && <button className="table__btn table__btn--ghost" onClick={() => setCorrecting(c)}>Correct owner email</button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {running && <div className="table__sub">Version {running.version} ({running.commit.slice(0, 7)})</div>}
        </section>

      {creating && <CreateModal signInUrl={signInUrl} onClose={() => setCreating(false)}
        onDone={(msg) => { setCreating(false); toast(msg); void reload(); }} />}
      {correcting && <OwnerEmailModal clinic={correcting} onClose={() => setCorrecting(null)}
        onDone={() => { setCorrecting(null); toast("Owner email changed. They can sign in with Google now."); void reload(); }} />}
    </>
  );
}

function CreateModal({ signInUrl, onClose, onDone }: { signInUrl: string; onClose: () => void; onDone: (msg: string) => void }) {
  const eu = useRegion() === "eu";
  const [f, setF] = useState({ name: "", location: "", timezone: eu ? "Europe/Paris" : "America/Phoenix", sms_from_number: "", owner_email: "", owner_name: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f, v: string) => setF({ ...f, [k]: v });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      await post("/admin/clinics", { ...f, sms_from_number: f.sms_from_number.trim() || null });
      onDone(`Clinic created. ${f.owner_email} can sign in at ${signInUrl}`);
    } catch (x) { setErr(x instanceof Error ? x.message : "Could not create clinic"); setBusy(false); }
  };

  return (
    <Modal title="Create clinic" sub={`The owner can add staff, connect Zenoti and change settings after sign-in. Data of this clinic stays in the ${eu ? "EU" : "US"}.`} onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">Clinic name<input className="input" value={f.name} onChange={(e) => set("name", e.target.value)} required maxLength={200} autoFocus /></label>
        <label className="field">Location<input className="input" value={f.location} onChange={(e) => set("location", e.target.value)} maxLength={200} placeholder={eu ? "Paris" : "Scottsdale, AZ"} /></label>
        <label className="field">Time zone
          <input className="input" list="admin-zones" value={f.timezone} onChange={(e) => set("timezone", e.target.value)} required />
          <datalist id="admin-zones">{timeZones(f.timezone).map((z) => <option key={z} value={z} />)}</datalist>
        </label>
        <label className="field">{eu ? "SMS sender name (optional)" : "SMS sender number (optional)"}<input className="input" value={f.sms_from_number} onChange={(e) => set("sms_from_number", e.target.value)} placeholder={eu ? "Clinique" : "+16025550100"} /></label>
        <label className="field">Owner Google email<input className="input" type="email" value={f.owner_email} onChange={(e) => set("owner_email", e.target.value)} required /></label>
        <label className="field">Owner name<input className="input" value={f.owner_name} onChange={(e) => set("owner_name", e.target.value)} maxLength={200} /></label>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>Cancel</button>
          <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? "Creating…" : "Create clinic"}</button>
        </div>
      </form>
    </Modal>
  );
}

function OwnerEmailModal({ clinic, onClose, onDone }: { clinic: Clinic; onClose: () => void; onDone: () => void }) {
  const current = clinic.users.find((u) => u.role === "owner")?.email ?? "";
  const [email, setEmail] = useState(current);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { await post(`/admin/clinics/${clinic.id}/owner-email`, { email }); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : "Could not change the email"); setBusy(false); }
  };

  return (
    <Modal title={`Owner email for ${clinic.name}`} sub="Only for a typing error. This closes when the owner signs in." onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">Owner Google email<input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>Cancel</button>
          <button className="conn__btn conn__btn--primary" disabled={busy || email.trim().toLowerCase() === current}>{busy ? "Saving…" : "Save email"}</button>
        </div>
      </form>
    </Modal>
  );
}
