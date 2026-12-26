"use client";
import { useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { useCan, useMe, useRoleLabel } from "@/components/me";
import { Roles, type CustomRole, type RolesData } from "@/components/roles";
import { Empty, ErrorState, Loading, Modal, SectionHead } from "@/components/ui";
import { useT } from "@/lib/i18n";

type Member = { id: string; email: string; name: string; role: "owner" | "staff" | "custom"; role_id: string | null; role_name: string | null };
// One value for the role pickers: a built-in role by name, a clinic's own role by its id.
const roleBody = (value: string) => (value === "owner" || value === "staff" ? { role: value } : { role: "custom", role_id: value });

export default function TeamPage() {
  const { t } = useT();
  const { data, error, loading, reload } = useApi<Member[]>("/team");
  const me = useMe();
  const isOwner = useCan()("team.manage");
  const roleLabel = useRoleLabel();
  const roles = useApi<RolesData>(isOwner ? "/roles" : null);
  const [adding, setAdding] = useState(false);
  const toast = useToast();

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    try { await fn(); toast(ok); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
  };
  const remove = (m: Member) => {
    if (!confirm(t("Remove {who}? They lose access at once.", { who: m.name || m.email }))) return;
    void act(() => api(`/team/${m.id}`, { method: "DELETE" }), t("Member removed"));
  };
  const setRole = (m: Member, role: string) =>
    act(() => api(`/team/${m.id}`, { method: "PATCH", body: JSON.stringify(roleBody(role)) }), t("Role changed"));

  return (
    <>
      <SectionHead title={t("Team")}
        sub={t("People who can sign in with Google. Owners manage connections, settings and the team. Front desk reviews and approves messages.")}
        actions={isOwner && (
          <button className="conn__btn conn__btn--primary" onClick={() => setAdding(true)}>
            <i className="ti ti-user-plus" aria-hidden="true" /> {t("Add team member")}
          </button>
        )} />

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={3} height={56} /> : !data || data.length === 0 ? (
        <Empty title={t("No team members")} />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>{t("Member")}</th><th>{t("Role")}</th>{isOwner && <th></th>}</tr></thead>
            <tbody>
              {data.map((m) => {
                const self = m.id === me?.user.id;
                return (
                  <tr key={m.id}>
                    <td>
                      <div className="table__name">{m.name || m.email}{self ? ` ${t("(you)")}` : ""}</div>
                      <div className="table__sub">{m.email}</div>
                    </td>
                    <td>
                      {isOwner && !self ? (
                        <select className="input" style={{ marginTop: 0, width: "auto", padding: "6px 10px", fontSize: 13 }}
                          value={m.role_id ?? m.role} aria-label={t("Role of {email}", { email: m.email })} onChange={(e) => setRole(m, e.target.value)}>
                          <RoleOptions roles={roles.data?.roles ?? []} />
                        </select>
                      ) : (
                        <span className={`risk-pill ${m.role === "owner" ? "badge--growth" : "badge--watch"}`}>{roleLabel(m.role, m.role_name)}</span>
                      )}
                    </td>
                    {isOwner && (
                      <td style={{ textAlign: "right" }}>
                        {!self && <button className="table__btn table__btn--ghost" onClick={() => remove(m)}>{t("Remove")}</button>}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {isOwner && roles.data && <Roles data={roles.data} reload={async () => { await roles.reload(); await reload(); }} />}

      {adding && <AddModal roles={roles.data?.roles ?? []} onClose={() => setAdding(false)} onDone={() => { setAdding(false); void reload(); }} />}
    </>
  );
}

function RoleOptions({ roles }: { roles: CustomRole[] }) {
  const { t } = useT();
  return (
    <>
      <option value="staff">{t("Front desk")}</option>
      <option value="owner">{t("Owner")}</option>
      {roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
    </>
  );
}

function AddModal({ roles, onClose, onDone }: { roles: CustomRole[]; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [role, setRole] = useState("staff");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { await post("/team", { email, name, ...roleBody(role) }); toast(t("Member added. They can sign in with Google now.")); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : t("Could not add member")); setBusy(false); }
  };

  return (
    <Modal title={t("Add team member")} sub={t("Use the email of their Google account.")} onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">{t("Email")}<input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
        <label className="field">{t("Name")}<input className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} /></label>
        <label className="field">{t("Role")}
          <select className="input" value={role} onChange={(e) => setRole(e.target.value)}>
            <RoleOptions roles={roles} />
          </select>
        </label>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>{t("Cancel")}</button>
          <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? t("Adding…") : t("Add member")}</button>
        </div>
      </form>
    </Modal>
  );
}
