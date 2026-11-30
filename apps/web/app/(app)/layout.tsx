"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { MeCtx, type Me } from "@/components/me";
import { post, useApi } from "@/lib/api";

const NAV: { label?: string; items: { href: string; icon: string; text: string }[] }[] = [
  { label: "Daily", items: [{ href: "/", icon: "ti-sun", text: "Today" }, { href: "/conversations", icon: "ti-messages", text: "Conversations" }] },
  {
    label: "Intelligence",
    items: [
      { href: "/at-risk", icon: "ti-activity-heartbeat", text: "At-risk patients" },
      { href: "/dormant", icon: "ti-users", text: "Dormant patients" },
      { href: "/reports", icon: "ti-chart-bar", text: "Reports" },
    ],
  },
  {
    label: "System",
    items: [
      { href: "/audit", icon: "ti-file-text", text: "Audit log" },
      { href: "/connections", icon: "ti-plug", text: "Connections" },
      { href: "/team", icon: "ti-users-group", text: "Team" },
      { href: "/settings", icon: "ti-settings", text: "Settings" },
      { href: "/overview", icon: "ti-sparkles", text: "Demo overview" },
    ],
  },
];

const initials = (s: string) => s.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join("") || "?";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { data: me, error, reload: reloadMe } = useApi<Me>("/me");
  // Settings fires this after saving, so the demo-mode banner appears or disappears at once.
  useEffect(() => {
    const on = () => void reloadMe();
    window.addEventListener("avishkar:me-changed", on);
    return () => window.removeEventListener("avishkar:me-changed", on);
  }, [reloadMe]);
  const [open, setOpen] = useState(false);

  useEffect(() => setOpen(false), [pathname]);

  if (error) {
    return <div className="login"><div className="login__card"><div className="state state--error">{error}</div></div></div>;
  }
  if (!me) return <div className="login" aria-busy="true"><div className="skeleton" style={{ width: 220, height: 24 }} /></div>;

  const signOut = async () => {
    await post("/auth/logout");
    router.push("/login");
  };
  const isActive = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));

  return (
    <MeCtx.Provider value={me}>
      <div className="topbar">
        <button className="topbar__btn" onClick={() => setOpen(true)} aria-label="Open menu"><i className="ti ti-menu-2" /></button>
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
              <div className="nav__label">{g.label}</div>
              {g.items.map((n) => (
                <Link key={n.href} href={n.href} className={`nav__item${isActive(n.href) ? " nav__item--active" : ""}`}>
                  <i className={`ti ${n.icon}`} /> {n.text}
                </Link>
              ))}
            </div>
          ))}
          <div className="nav__footer">
            <button className="workspace" style={{ marginTop: "1rem", marginBottom: 0, width: "100%", border: "none", cursor: "pointer", textAlign: "left", font: "inherit" }}
              onClick={signOut} title="Sign out" aria-label="Sign out">
              <div className="workspace__dot">{initials(me.user.name || me.user.email)}</div>
              <div className="workspace__text">
                <div className="workspace__name">{me.user.name || me.user.email}</div>
                <div className="workspace__role">{me.user.role === "owner" ? "Account owner" : "Staff"} · Sign out</div>
              </div>
            </button>
          </div>
        </aside>
        <main className="main">
          {me.tenant.demo?.enabled && (
            <div className="demo-banner" role="status">
              <strong>Demo mode is on.</strong> Every text goes to {me.tenant.demo.phone ?? "nobody (no demo phone, texts are blocked)"} and
              every email to {me.tenant.demo.email ?? "nobody (no demo email, emails are blocked)"}. No patient is contacted.
              {" "}<Link href="/settings">Change in Settings</Link>
            </div>
          )}
          {me.tenant.quiet_hours_off && (
            <div className="demo-banner" role="status">
              <strong>Quiet hours are off (test).</strong> Texts are sent at any hour, also to patients, with no 9:00 to 21:00 limit.
              {" "}<Link href="/settings">Change in Settings</Link>
            </div>
          )}
          {children}
        </main>
      </div>
    </MeCtx.Provider>
  );
}
