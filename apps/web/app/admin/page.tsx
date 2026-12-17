"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { post, useApi, ago } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Empty, ErrorState, Loading, Modal } from "@/components/ui";

type User = { id: string; email: string; name: string; role: string };
type Clinic = {
  id: string; name: string; location: string; timezone: string; sms_from_number: string | null; created_at: string;
  users: User[]; patients: number;
  connections: { provider: string; center: string; state: string; last_synced_at: string | null }[];
};

const ZONES = ["America/New_York", "America/Chicago", "America/Denver", "America/Phoenix", "America/Los_Angeles", "America/Anchorage", "Pacific/Honolulu"];

export default function AdminPage() {
  const router = useRouter();
  const { data: me, error: meError } = useApi<{ email: string }>("/admin/me");
  const { data, error, loading, reload } = useApi<Clinic[]>(me ? "/admin/clinics" : null);
  const [creating, setCreating] = useState(false);
  const [addingTo, setAddingTo] = useState<Clinic | null>(null);
  const toast = useToast();

  const signOut = async () => { await post("/admin/auth/logout"); router.push("/admin/login"); };
  if (meError) return <div className="login"><div className="login__card"><div className="state state--error">{meError}</div></div></div>;
  if (!me) return <div className="login" aria-busy="true"><div className="skeleton" style={{ width: 220, height: 24 }} /></div>;

  const signInUrl = typeof window !== "undefined" ? `${window.location.origin}/login` : "/login";

  return (
    <>
      <div className="topbar" style={{ display: "flex", justifyContent: "space-between" }}>
        <div className="brand" style={{ padding: 0 }}><img className="brand__logo" src="/logo.svg" alt="" width={44} height={44} /><div className="brand__name">avishkar · platform admin</div></div>
        <button className="conn__btn" onClick={signOut}>{me.email} · Sign out</button>
      </div>
      <main className="main">
        <section className="page page--active" style={{ margin: "0 auto" }}>
          <h1 className="h1">Clinics</h1>
          <div className="sub">Create a clinic and its first owner. The owner then signs in with Google at <strong>{signInUrl}</strong> and starts setup (Connections, Settings, Team).</div>
          <div className="chips"><button className="chip chip--active" onClick={() => setCreating(true)}>+ Create clinic</button></div>

          {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={3} height={56} /> : !data || data.length === 0 ? (
            <Empty title="No clinics yet" text="Create the first clinic to get started." />
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Clinic</th><th>People</th><th>Patients</th><th>PMS sync</th><th>SMS number</th><th></th></tr></thead>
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
                      <td><button className="table__btn table__btn--ghost" onClick={() => setAddingTo(c)}>Add user</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </main>

      {creating && <CreateModal signInUrl={signInUrl} onClose={() => setCreating(false)}
        onDone={(msg) => { setCreating(false); toast(msg); void reload(); }} />}
      {addingTo && <UserModal clinic={addingTo} onClose={() => setAddingTo(null)}
        onDone={() => { setAddingTo(null); toast("User added. They can sign in with Google now."); void reload(); }} />}
    </>
  );
}

function CreateModal({ signInUrl, onClose, onDone }: { signInUrl: string; onClose: () => void; onDone: (msg: string) => void }) {
  const [f, setF] = useState({ name: "", location: "", timezone: "America/Phoenix", sms_from_number: "", owner_email: "", owner_name: "" });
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
    <Modal title="Create clinic" sub="The owner can add staff, connect Zenoti and change settings after sign-in." onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">Clinic name<input className="input" value={f.name} onChange={(e) => set("name", e.target.value)} required maxLength={200} autoFocus /></label>
        <label className="field">Location<input className="input" value={f.location} onChange={(e) => set("location", e.target.value)} maxLength={200} placeholder="Scottsdale, AZ" /></label>
        <label className="field">Time zone
          <input className="input" list="admin-zones" value={f.timezone} onChange={(e) => set("timezone", e.target.value)} required />
          <datalist id="admin-zones">{ZONES.map((z) => <option key={z} value={z} />)}</datalist>
        </label>
        <label className="field">SMS sender number (optional)<input className="input" value={f.sms_from_number} onChange={(e) => set("sms_from_number", e.target.value)} placeholder="+16025550100" /></label>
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

function UserModal({ clinic, onClose, onDone }: { clinic: Clinic; onClose: () => void; onDone: () => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("owner");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { await post(`/admin/clinics/${clinic.id}/users`, { email, name, role }); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : "Could not add user"); setBusy(false); }
  };

  return (
    <Modal title={`Add user to ${clinic.name}`} sub="One email can belong to one clinic only." onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">Google email<input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
        <label className="field">Name<input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} /></label>
        <label className="field">Role
          <select className="input" value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="owner">Owner</option>
            <option value="staff">Staff</option>
          </select>
        </label>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>Cancel</button>
          <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? "Adding…" : "Add user"}</button>
        </div>
      </form>
    </Modal>
  );
}
