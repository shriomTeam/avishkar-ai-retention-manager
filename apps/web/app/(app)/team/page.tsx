"use client";
import { useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { useMe } from "@/components/me";
import { Crumb, Empty, ErrorState, Loading, Modal } from "@/components/ui";

type Member = { id: string; email: string; name: string; role: "owner" | "staff" };

export default function TeamPage() {
  const { data, error, loading, reload } = useApi<Member[]>("/team");
  const me = useMe();
  const isOwner = me?.user.role === "owner";
  const [adding, setAdding] = useState(false);
  const toast = useToast();

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); toast(ok); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : "Something went wrong", true); }
  };
  const remove = (m: Member) => {
    if (!confirm(`Remove ${m.name || m.email}? They lose access at once.`)) return;
    void act(() => api(`/team/${m.id}`, { method: "DELETE" }), "Member removed");
  };
  const setRole = (m: Member, role: string) =>
    act(() => api(`/team/${m.id}`, { method: "PATCH", body: JSON.stringify({ role }) }), "Role changed");

  return (
    <section className="page page--active">
      <Crumb items={["Workspace", "System", "Team"]} />
      <h1 className="h1">Team</h1>
      <div className="sub">
        People who can sign in with Google. Owners manage connections, settings and the team. Staff review and approve messages.
      </div>

      {isOwner && (
        <div className="chips">
          <button className="chip chip--active" onClick={() => setAdding(true)}>+ Add team member</button>
        </div>
      )}

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={3} height={56} /> : !data || data.length === 0 ? (
        <Empty title="No team members" />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Member</th><th>Role</th>{isOwner && <th></th>}</tr></thead>
            <tbody>
              {data.map((m) => {
                const self = m.id === me?.user.id;
                return (
                  <tr key={m.id}>
                    <td>
                      <div className="table__name">{m.name || m.email}{self ? " (you)" : ""}</div>
                      <div className="table__sub">{m.email}</div>
                    </td>
                    <td>
                      {isOwner && !self ? (
                        <select className="input" style={{ marginTop: 0, width: "auto", padding: "6px 10px", fontSize: 13 }}
                          value={m.role} aria-label={`Role of ${m.email}`} onChange={(e) => setRole(m, e.target.value)}>
                          <option value="owner">Owner</option>
                          <option value="staff">Staff</option>
                        </select>
                      ) : (
                        <span className={`risk-pill ${m.role === "owner" ? "badge--growth" : "badge--watch"}`}>{m.role === "owner" ? "Owner" : "Staff"}</span>
                      )}
                    </td>
                    {isOwner && (
                      <td style={{ textAlign: "right" }}>
                        {!self && <button className="table__btn table__btn--ghost" onClick={() => remove(m)}>Remove</button>}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {adding && <AddModal onClose={() => setAdding(false)} onDone={() => { setAdding(false); void reload(); }} />}
    </section>
  );
}

function AddModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("staff");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { await post("/team", { email, name, role }); toast("Member added. They can sign in with Google now."); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : "Could not add member"); setBusy(false); }
  };

  return (
    <Modal title="Add team member" sub="Use the email of their Google account." onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">Email<input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
        <label className="field">Name<input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} /></label>
        <label className="field">Role
          <select className="input" value={role} onChange={(e) => setRole(e.target.value)}>
            <option value="staff">Staff: review and approve messages</option>
            <option value="owner">Owner: also manage connections, settings and team</option>
          </select>
        </label>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>Cancel</button>
          <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? "Adding…" : "Add member"}</button>
        </div>
      </form>
    </Modal>
  );
}
