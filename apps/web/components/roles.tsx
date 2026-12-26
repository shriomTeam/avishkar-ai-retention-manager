"use client";
import { useState } from "react";
import { api, post } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Empty, Modal, SectionHead } from "@/components/ui";
import { T, useT } from "@/lib/i18n";
import type { Permission } from "@/components/me";

export type CustomRole = { id: string; name: string; permissions: Permission[] };
export type RolesData = { roles: CustomRole[]; grantable: Permission[]; implies: Partial<Record<Permission, Permission[]>> };

const LABELS: Partial<Record<Permission, string>> = {
  "patients.view": T("See patients, Today, Nurture and messages"),
  "messages.send": T("Approve, send and reply to one patient at a time"),
  "messages.bulk_send": T("Send to many patients at once"),
  "dnc.set": T("Mark a patient as do not contact"),
  "dnc.lift": T("Remove do not contact"),
  "reports.view": T("See reports"),
  "audit.view": T("See the activity log"),
  "audit.export": T("Download the activity log"),
  "templates.manage": T("Write and approve messages, brand voice and Nurture steps"),
  "data.import": T("Import client files"),
  "connections.manage": T("Manage connections and sending channels"),
  "settings.manage": T("Change clinic settings"),
};

/** The clinic's own roles. Only owners see this: the team and roles stay with them. */
export function Roles({ data, reload }: { data: RolesData; reload: () => Promise<void> }) {
  const { t } = useT();
  const toast = useToast();
  const [editing, setEditing] = useState<CustomRole | "new" | null>(null);
  const remove = async (r: CustomRole) => {
    if (!confirm(t("Delete the role {name}?", { name: r.name }))) return;
    try { await api(`/roles/${r.id}`, { method: "DELETE" }); toast(t("Role deleted")); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
  };
  return (
    <div style={{ marginTop: "2.5rem" }}>
      <SectionHead title={t("Your own roles")}
        sub={t("Make a role with exactly the access someone needs. A change applies at once. Only owners can manage the team and roles.")}
        actions={<button className="conn__btn conn__btn--primary" onClick={() => setEditing("new")}>{t("New role")}</button>} />
      {data.roles.length === 0 ? <Empty title={t("No roles of your own yet")} /> : (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>{t("Role")}</th><th>{t("Access")}</th><th></th></tr></thead>
            <tbody>
              {data.roles.map((r) => (
                <tr key={r.id}>
                  <td><div className="table__name">{r.name}</div></td>
                  <td style={{ fontSize: 13 }}>{r.permissions.map((p) => <div key={p}>{t(LABELS[p] ?? p)}</div>)}</td>
                  <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                    <button className="table__btn table__btn--ghost" onClick={() => setEditing(r)}>{t("Edit")}</button>{" "}
                    <button className="table__btn table__btn--ghost" onClick={() => void remove(r)}>{t("Remove")}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && <RoleModal role={editing === "new" ? null : editing} data={data} onClose={() => setEditing(null)}
        onDone={() => { setEditing(null); void reload(); }} />}
    </div>
  );
}

function RoleModal({ role, data, onClose, onDone }: { role: CustomRole | null; data: RolesData; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const toast = useToast();
  const [name, setName] = useState(role?.name ?? "");
  const [chosen, setChosen] = useState<Set<Permission>>(new Set(role?.permissions ?? []));
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // What the ticked permissions need is ticked too, and cannot be taken away on its own.
  const needed = new Set([...chosen].flatMap((p) => data.implies[p] ?? []));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    const body = { name, permissions: [...new Set([...chosen, ...needed])] };
    try {
      if (role) await api(`/roles/${role.id}`, { method: "PUT", body: JSON.stringify(body) });
      else await post("/roles", body);
      toast(t("Role saved")); onDone();
    } catch (x) { setErr(x instanceof Error ? x.message : t("Something went wrong")); setBusy(false); }
  };

  return (
    <Modal title={role ? t("Edit role") : t("New role")} onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">{t("Name")}<input className="input" value={name} onChange={(e) => setName(e.target.value)} required maxLength={60} autoFocus /></label>
        <fieldset style={{ border: "none", padding: 0, margin: "12px 0", display: "grid", gap: 8 }}>
          <legend className="field">{t("Access")}</legend>
          {data.grantable.map((p) => (
            <label key={p} style={{ display: "flex", gap: 8, alignItems: "flex-start", fontSize: 14 }}>
              <input type="checkbox" checked={chosen.has(p) || needed.has(p)} disabled={needed.has(p)}
                onChange={(e) => setChosen((s) => { const n = new Set(s); if (e.target.checked) n.add(p); else n.delete(p); return n; })} />
              {t(LABELS[p] ?? p)}
            </label>
          ))}
        </fieldset>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>{t("Cancel")}</button>
          <button className="conn__btn conn__btn--primary" disabled={busy || !name.trim() || chosen.size === 0}>{busy ? t("Saving…") : t("Save")}</button>
        </div>
      </form>
    </Modal>
  );
}
