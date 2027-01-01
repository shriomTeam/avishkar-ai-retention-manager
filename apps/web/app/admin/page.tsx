"use client";
import Link from "next/link";
import { useState } from "react";
import { api, post, useApi, ago } from "@/lib/api";
import { AdminShell } from "@/components/admin-shell";
import { useToast } from "@/components/toast";
import { Empty, ErrorState, Loading, Modal } from "@/components/ui";
import { timeZones } from "@/lib/timezones";
import { useRegion } from "@/lib/region";

type User = { id: string; email: string; name: string; role: string };
type Clinic = {
  id: string; name: string; location: string; timezone: string; sms_from_number: string | null; created_at: string;
  users: User[]; patients: number; in_use: boolean; platform_access_enabled: boolean;
  messages: { in_use: number; in_review: number; waiting_cards: number };
  connections: { provider: string; center: string; state: string; last_synced_at: string | null }[];
};

type Staff = {
  id: string | null; email: string; name: string; enabled: boolean;
  created_at: string | null; created_by: string; from_deploy: boolean;
};
type StaffList = { staff: Staff[]; can_edit: boolean };

export default function AdminPage() {
  return <AdminShell><Clinics /><PlatformAccess /></AdminShell>;
}

function Clinics() {
  const { data, error, loading, reload } = useApi<Clinic[]>("/admin/clinics");
  const [creating, setCreating] = useState(false);
  const [correcting, setCorrecting] = useState<Clinic | null>(null);
  const toast = useToast();
  const { data: running } = useApi<{ version: string; commit: string }>("/version");
  const { data: who } = useApi<{ email: string; root: boolean }>("/admin/me");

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
                <thead><tr><th>Clinic</th><th>People</th><th>Patients</th><th>PMS sync</th><th>SMS number</th><th>Message templates</th><th>Avishkar access</th><th></th></tr></thead>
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
                      <td style={{ fontSize: 13 }}><AccessCell clinic={c} canEdit={who?.root ?? false} onChanged={reload} /></td>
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

/** The clinic's switch, and the way in. Switching it off puts every Avishkar person out on their next request. */
function AccessCell({ clinic, canEdit, onChanged }: { clinic: Clinic; canEdit: boolean; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const toast = useToast();
  const on = clinic.platform_access_enabled;

  const flip = async () => {
    setBusy(true); setErr(null);
    try {
      await post(`/admin/clinics/${clinic.id}/platform-access`, { enabled: !on });
      toast(on ? `Avishkar access switched off for ${clinic.name}` : `Avishkar access switched on for ${clinic.name}`);
      void onChanged();
    } catch (x) { setErr(x instanceof Error ? x.message : "Could not change access"); }
    finally { setBusy(false); }
  };

  const open = async () => {
    setBusy(true); setErr(null);
    try {
      await post(`/admin/clinics/${clinic.id}/open`);
      window.location.href = "/";  // the clinic app, now as Avishkar support
    } catch (x) { setErr(x instanceof Error ? x.message : "Could not open this clinic"); setBusy(false); }
  };

  return (
    <>
      <div>{on ? "On" : "Off"}</div>
      <div style={{ display: "flex", gap: 6, marginTop: 4, flexWrap: "wrap" }}>
        {on && <button className="table__btn" onClick={open} disabled={busy}>Open clinic</button>}
        {canEdit && <button className="table__btn table__btn--ghost" onClick={flip} disabled={busy}>{on ? "Switch off" : "Switch on"}</button>}
      </div>
      {err && <div className="form-error" role="alert">{err}</div>}
    </>
  );
}

/** Who at Avishkar may sign in here and open a clinic. These people are never part of a clinic's team. */
function PlatformAccess() {
  const { data, error, loading, reload } = useApi<StaffList>("/admin/staff");
  const [f, setF] = useState({ email: "", name: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const act = async (run: () => Promise<unknown>, msg: string) => {
    setBusy(true); setErr(null);
    try { await run(); toast(msg); void reload(); }
    catch (x) { setErr(x instanceof Error ? x.message : "Something went wrong"); }
    finally { setBusy(false); }
  };

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    await act(() => post("/admin/staff", f), `${f.email} can open a clinic now`);
    setF({ email: "", name: "" });
  };

  const canEdit = data?.can_edit ?? false;

  return (
    <section className="page page--active" style={{ margin: "24px auto 0" }}>
      <h1 className="h1">Avishkar access</h1>
      <div className="sub">
        The people here can sign in to this admin screen and open a clinic from the table above. They are never part
        of a clinic&apos;s team, so they do not appear in its Settings &rsaquo; Team — but every clinic they open, and
        everything they do inside it, is written to that clinic&apos;s activity log. Switch a clinic off in the table
        to keep everyone out of it.
        {!canEdit && <> Only an admin on the deploy&apos;s own list (<code>PLATFORM_ADMIN_EMAILS</code>) can change this list.</>}
        {canEdit && <> What they reached, reads included, is in the <Link href="/admin/access-log">Avishkar access log</Link>.</>}
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={2} height={44} /> : (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Email</th><th>Name</th><th>Added by</th><th>Access</th><th></th></tr></thead>
            <tbody>
              {(data?.staff ?? []).map((s) => (
                <tr key={s.email}>
                  <td><div className="table__name">{s.email}</div>
                    {s.from_deploy && <div className="table__sub">From the deploy&apos;s own list</div>}</td>
                  <td style={{ fontSize: 13 }}>{s.name || <span className="table__sub">—</span>}</td>
                  <td style={{ fontSize: 13 }}>{s.created_by || <span className="table__sub">—</span>}</td>
                  <td style={{ fontSize: 13 }}>{s.enabled ? "On" : "Off"}</td>
                  <td>
                    {canEdit && !s.from_deploy && s.id && (
                      <div style={{ display: "flex", gap: 6 }}>
                        <button className="table__btn table__btn--ghost" disabled={busy}
                          onClick={() => void act(() => api(`/admin/staff/${s.id}`, { method: "PATCH", body: JSON.stringify({ enabled: !s.enabled }) }),
                            s.enabled ? `${s.email} switched off` : `${s.email} switched on`)}>
                          {s.enabled ? "Switch off" : "Switch on"}
                        </button>
                        <button className="table__btn table__btn--ghost" disabled={busy}
                          onClick={() => void act(() => api(`/admin/staff/${s.id}`, { method: "DELETE" }), `${s.email} removed`)}>
                          Remove
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {canEdit && (
        <form onSubmit={add} style={{ display: "flex", gap: 8, alignItems: "flex-end", marginTop: 12, flexWrap: "wrap" }}>
          <label className="field" style={{ marginBottom: 0 }}>Google email
            <input className="input" type="email" value={f.email} required placeholder="name@avishkar.app"
              onChange={(e) => setF({ ...f, email: e.target.value })} />
          </label>
          <label className="field" style={{ marginBottom: 0 }}>Name
            <input className="input" value={f.name} maxLength={200}
              onChange={(e) => setF({ ...f, name: e.target.value })} />
          </label>
          <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? "Adding…" : "Add person"}</button>
        </form>
      )}
      {err && <div className="form-error" role="alert">{err}</div>}
    </section>
  );
}
