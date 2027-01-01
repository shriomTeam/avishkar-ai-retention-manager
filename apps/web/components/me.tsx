"use client";
import { createContext, useContext } from "react";
import { T, useT } from "@/lib/i18n";

/** What a role may do. The same names as app/core/permissions.py in the API, which is what enforces them. */
export type Permission =
  | "patients.view" | "messages.send" | "messages.bulk_send" | "dnc.set" | "dnc.lift" | "reports.view" | "audit.view"
  | "audit.export" | "templates.manage" | "data.import" | "connections.manage" | "settings.manage" | "team.manage"
  | "patients.anonymise" | "patients.export" | "whatsapp.rates";

export type Me = {
  // `id` is null and `platform` true for an Avishkar person who opened this clinic from /admin: they have no
  // user row here, which is why they can never appear in Settings > Team.
  user: { id: string | null; email: string; name: string; role: string; role_name: string | null;
    platform?: boolean; permissions: Permission[] };
  tenant: { id: string; name: string; location: string; timezone: string; currency?: string;
    demo?: { enabled: boolean; phone: string | null; email: string | null }; quiet_hours_off?: boolean; sending_paused?: boolean };
};
export const MeCtx = createContext<Me | null>(null);
export const useMe = () => useContext(MeCtx);
/** May the signed-in person do this? Only hides controls: the API checks every request itself. */
export const useCan = () => {
  const me = useMe();
  return (p: Permission) => !!me?.user.permissions.includes(p);
};

const BUILT_IN: Record<string, string> = { owner: T("Owner"), staff: T("Front desk") };
export const useRoleLabel = () => {
  const { t } = useT();
  return (role: string, roleName?: string | null) => roleName || t(BUILT_IN[role] ?? "Front desk");
};
