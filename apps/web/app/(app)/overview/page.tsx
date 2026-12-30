"use client";
import Link from "next/link";
import { T, useT } from "@/lib/i18n";
import { useRegion } from "@/lib/region";

const CARDS = [
  { href: "/", icon: "ti-sun", title: T("Today"), text: T("The daily list of patients needing action. Sticky-note view, 10-min review, one-click approvals.") },
  { href: "/at-risk", icon: "ti-activity-heartbeat", title: T("At-risk patients"), text: T("Churn prediction before patients lapse. Intervene 30–60 days early.") },
  { href: "/dormant", icon: "ti-users", title: T("Dormant list"), text: T("Patients who already lapsed, ranked by recovery value. A ready message for each.") },
  { href: "/reports", icon: "ti-chart-bar", title: T("Reports"), text: T("Revenue recovered, bookings generated, breakdown by treatment, provider, and action.") },
  { href: "/audit", icon: "ti-file-text", title: T("Audit log"), text: T("Every message, every approval, every outcome. A record that cannot be edited, ready for a HIPAA audit.") },
  { href: "/connections", icon: "ti-plug", title: T("Connections"), text: T("Plug into any PMS. SMS, email, WhatsApp, phone tasks. Switch channels per patient.") },
];

const EU_AUDIT_TEXT = T("Every message, every approval, every outcome. A record that cannot be edited.");

export default function OverviewPage() {
  const { t } = useT();
  const eu = useRegion() === "eu";
  return (
    <section className="page page--active">
      <div className="welcome">
        <div className="welcome__kicker">{t("Avishkar · AI Retention Manager")}</div>
        <h1 className="welcome__h1">{t("The retention specialist your medspa couldn't afford to hire")}</h1>
        <div className="welcome__sub">
          {t("Avishkar watches every patient every day, decides the specific action for each one, and handles the outreach — your team approves what goes out. Works with whatever PMS you already use.")}
        </div>
        <div className="pill-row">
          <div className="pill">{eu ? t("Built around GDPR") : t("Built for HIPAA")}</div>
          <div className="pill">{eu ? t("French SMS rules built in") : t("TCPA rules built in")}</div>
          <div className="pill">{t("Works with Boulevard, Zenoti, Jane, Mangomint, PatientNow")}</div>
          <div className="pill">{t("You pay on recovered revenue")}</div>
        </div>
        <Link href="/" className="cta-btn" style={{ textDecoration: "none", display: "inline-block" }}>{t("Start the walkthrough →")}</Link>
        <div className="welcome__grid">
          {CARDS.map((c) => (
            <Link key={c.href} href={c.href} className="welcome__card" style={{ textDecoration: "none", color: "inherit" }}>
              <div className="welcome__card-icon"><i className={`ti ${c.icon}`} /></div>
              <div className="welcome__card-title">{t(c.title)}</div>
              <div className="welcome__card-text">{t(eu && c.href === "/audit" ? EU_AUDIT_TEXT : c.text)}</div>
            </Link>
          ))}
        </div>
      </div>
    </section>
  );
}
