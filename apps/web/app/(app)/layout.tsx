"use client";
import { PauseButton } from "@/components/pause";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { MeCtx, useRoleLabel, type Me, type Permission } from "@/components/me";
import { post, setCurrency, useApi } from "@/lib/api";
import { SessionGuard } from "@/components/session-guard";
import { LangToggle, T, useT } from "@/lib/i18n";

const NAV: { label?: string; items: { href: string; icon: string; text: string; needs?: Permission }[] }[] = [
  { label: T("Daily"), items: [{ needs: "patients.view", href: "/", icon: "ti-sun", text: T("Today") }, { needs: "patients.view", href: "/nurture", icon: "ti-plant-2", text: T("Nurture") }] },
  { label: T("Conversations"), items: [{ needs: "patients.view", href: "/conversations", icon: "ti-messages", text: T("Messages") }] },
  {
    label: T("Intelligence"),
    items: [
      { needs: "patients.view", href: "/at-risk", icon: "ti-activity-heartbeat", text: T("At-risk patients") },
      { needs: "patients.view", href: "/dormant", icon: "ti-users", text: T("Dormant patients") },
      { needs: "reports.view", href: "/reports", icon: "ti-chart-bar", text: T("Reports") },
    ],
  },
  {
    label: T("System"),
    items: [
      { href: "/settings", icon: "ti-settings", text: T("Settings") },
      { href: "/overview", icon: "ti-sparkles", text: T("Demo overview") },
    ],
  },
];

const initials = (s: string) => s.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("") || "?";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { t } = useT();
  const { data: me, error, reload: reloadMe } = useApi<Me>("/me");
  // Settings fires this after saving, so the demo-mode banner appears or disappears at once.
  useEffect(() => {
    const on = () => void reloadMe();
    window.addEventListener("avishkar:me-changed", on);
    return () => window.removeEventListener("avishkar:me-changed", on);
  }, [reloadMe]);
  const [open, setOpen] = useState(false);
  const roleLabel = useRoleLabel();
  const { data: running } = useApi<{ version: string; commit: string }>("/version");
  const can = (p?: Permission) => !p || !!me?.user.permissions.includes(p);
  // A role with no access to patients has no Today page: start it in Settings.
  const lost = !!me && pathname === "/" && !me.user.permissions.includes("patients.view");
  useEffect(() => { if (lost) router.replace("/settings"); }, [lost, router]);

  useEffect(() => setOpen(false), [pathname]);

  if (error) {
    return <div className="login"><div className="login__card"><div className="state state--error">{error}</div></div></div>;
  }
  if (!me) return <div className="login" aria-busy="true"><div className="skeleton" style={{ width: 220, height: 24 }} /></div>;

  setCurrency(me.tenant.currency);
  const signOut = async () => {
    await post("/auth/logout");
    router.push("/login");
  };
  const isActive = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));

  return (
    <MeCtx.Provider value={me}>
      <SessionGuard />
      <div className="topbar">
        <button className="topbar__btn" onClick={() => setOpen(true)} aria-label={t("Open menu")}><i className="ti ti-menu-2" /></button>
        <div className="brand"><div className="brand__mark">∞</div><div className="brand__name">avishkar</div></div>
      </div>
      <div className={`drawer-backdrop${open ? " drawer-backdrop--open" : ""}`} onClick={() => setOpen(false)} />
      <div className="shell">
        <aside className={`sidebar${open ? " sidebar--open" : ""}`}>
          <div className="brand"><div className="brand__mark">∞</div><div className="brand__name">avishkar</div></div>
          <div className="workspace">
            <div className="workspace__dot">{initials(me.tenant.name).slice(0, 1)}</div>
            <div className="workspace__text">
              <div className="workspace__name">{me.tenant.name}</div>
              <div className="workspace__role">{me.tenant.location}</div>
            </div>
          </div>
          {NAV.map((g) => (
            <div key={g.label}>
              <div className="nav__label">{g.label ? t(g.label) : null}</div>
              {g.items.filter((n) => can(n.needs)).map((n) => (
                <Link key={n.href} href={n.href} className={`nav__item${isActive(n.href) ? " nav__item--active" : ""}`}>
                  <i className={`ti ${n.icon}`} /> {t(n.text)}
                </Link>
              ))}
            </div>
          ))}
          <div className="nav__footer">
            <button className="workspace" style={{ marginTop: "1rem", marginBottom: 0, width: "100%", border: "none", cursor: "pointer", textAlign: "left", font: "inherit" }}
              onClick={signOut} title={t("Sign out")} aria-label={t("Sign out")}>
              <div className="workspace__dot">{initials(me.user.name || me.user.email)}</div>
              <div className="workspace__text">
                <div className="workspace__name">{me.user.name || me.user.email}</div>
                <div className="workspace__role">{me.user.role === "owner" ? t("Account owner") : roleLabel(me.user.role, me.user.role_name)} · {t("Sign out")}</div>
              </div>
            </button>
            {running && <div className="table__sub" style={{ textAlign: "center" }} title={running.commit.slice(0, 7)}>{t("Version {v}", { v: running.version })}</div>}
          </div>
        </aside>
        <main className="main">
          <div className="langbar"><LangToggle /></div>
          {me.user.platform && (
            <div className="demo-banner" role="status">
              <strong>You are in this clinic as Avishkar support.</strong>{" "}
              You are not part of this team, and everything you do here is written to the clinic&apos;s activity log.
            </div>
          )}
          {me.tenant.demo?.enabled && (
            <div className="demo-banner" role="status">
              <strong>{t("Demo mode is on.")}</strong>{" "}
              {t("Every text goes to {phone} and every email to {email}. No patient is contacted.", {
                phone: me.tenant.demo.phone ?? t("nobody (no demo phone, texts are blocked)"),
                email: me.tenant.demo.email ?? t("nobody (no demo email, emails are blocked)"),
              })}
              {" "}<Link href="/settings">{t("Change in Settings")}</Link>
            </div>
          )}
          {me.tenant.sending_paused && (
            <div className="demo-banner" role="status">
              <strong>{t("All messages are paused.")}</strong> {t("Nothing is sent to patients.")}
              {can("settings.manage") && <>{" "}<PauseButton paused /></>}
            </div>
          )}
          {me.tenant.quiet_hours_off && (
            <div className="demo-banner" role="status">
              <strong>{t("Quiet hours are off (test).")}</strong> {t("Texts are sent at any hour, also to patients, with no 9:00 to 21:00 limit.")}
              {" "}<Link href="/settings">{t("Change in Settings")}</Link>
            </div>
          )}
          {children}
        </main>
      </div>
    </MeCtx.Provider>
  );
}
