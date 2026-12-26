"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useCan, useMe } from "@/components/me";
import { Crumb } from "@/components/ui";
import { T, useT } from "@/lib/i18n";

/** Settings holds everything about how the clinic's workspace runs, one tab each. */
const SETTINGS_TABS = [
  { href: "/settings", icon: "ti-adjustments-horizontal", text: T("General") },
  { href: "/settings/voice", icon: "ti-message-heart", text: T("Brand voice") },
  { href: "/settings/team", icon: "ti-users-group", text: T("Team") },
  { href: "/settings/connections", icon: "ti-plug", text: T("Connections") },
  { href: "/settings/audit", icon: "ti-file-text", text: T("Audit log") },
  { href: "/settings/sending", icon: "ti-send", text: T("How sending works") },
  { href: "/settings/security", icon: "ti-lock", text: T("Security & privacy") },
  { href: "/settings/privacy", icon: "ti-user-x", text: T("Patient requests") },
];

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { t } = useT();
  const me = useMe();
  const can = useCan();
  const active = SETTINGS_TABS.find((t) => (t.href === "/settings" ? pathname === "/settings" : pathname.startsWith(t.href))) ?? SETTINGS_TABS[0];

  // On narrow screens the tabs scroll sideways: keep the open tab in view, and fade the edge that hides more tabs.
  const bar = useRef<HTMLElement>(null);
  const [more, setMore] = useState({ left: false, right: false });
  useEffect(() => {
    const el = bar.current;
    if (!el) return;
    const update = () => setMore({ left: el.scrollLeft > 4, right: el.scrollLeft + el.clientWidth < el.scrollWidth - 4 });
    el.querySelector<HTMLElement>(".tabs__item--active")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    update();
    el.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    return () => { el.removeEventListener("scroll", update); window.removeEventListener("resize", update); };
  }, [pathname]);

  return (
    <section className="page page--active settings">
      <Crumb items={[t("Workspace"), t("Settings"), t(active.text)]} />
      <h1 className="h1">{t("Settings")}</h1>
      <div className="sub">
        {me && can("settings.manage")
          ? t("Everything about how {clinic} runs in Avishkar: your clinic, your team, connections and the rules that protect patients.", { clinic: me.tenant.name })
          : t("Your role cannot change these settings. You can read them here.")}
      </div>
      <nav ref={bar} className={`tabs${more.left ? " tabs--more-left" : ""}${more.right ? " tabs--more-right" : ""}`} aria-label={t("Settings sections")}>
        {SETTINGS_TABS.filter((x) => (x.href !== "/settings/audit" || can("audit.view")) && (x.href !== "/settings/privacy" || can("patients.data"))).map((x) => (
          <Link key={x.href} href={x.href} className={`tabs__item${x === active ? " tabs__item--active" : ""}`}
            aria-current={x === active ? "page" : undefined}>
            <i className={`ti ${x.icon}`} aria-hidden="true" /> {t(x.text)}
          </Link>
        ))}
      </nav>
      <div className="settings__panel">{children}</div>
    </section>
  );
}
