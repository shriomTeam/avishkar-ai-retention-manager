import Link from "next/link";

const CARDS = [
  { href: "/", icon: "ti-sun", title: "Today", text: "The daily list of patients needing action. Sticky-note view, 10-min review, one-click approvals." },
  { href: "/at-risk", icon: "ti-activity-heartbeat", title: "At-risk patients", text: "Churn prediction before patients lapse. Intervene 30–60 days early." },
  { href: "/dormant", icon: "ti-users", title: "Dormant list", text: "Patients who already lapsed, ranked by recovery value. AI-drafted outreach for each." },
  { href: "/reports", icon: "ti-chart-bar", title: "Reports", text: "Revenue recovered, bookings generated, breakdown by treatment, provider, and action." },
  { href: "/audit", icon: "ti-file-text", title: "Audit log", text: "Every message, every approval, every outcome. A record that cannot be edited, ready for a HIPAA audit." },
  { href: "/connections", icon: "ti-plug", title: "Connections", text: "Plug into any PMS. SMS, email, WhatsApp, phone tasks. Switch channels per patient." },
];

export default function OverviewPage() {
  return (
    <section className="page page--active">
      <div className="welcome">
        <div className="welcome__kicker">Avishkar · AI Retention Manager</div>
        <h1 className="welcome__h1">The retention specialist your medspa couldn&apos;t afford to hire</h1>
        <div className="welcome__sub">
          Avishkar watches every patient every day, decides the specific action for each one, and handles the outreach — your team approves what goes out. Works with whatever PMS you already use.
        </div>
        <div className="pill-row">
          <div className="pill">Built for HIPAA</div>
          <div className="pill">TCPA rules built in</div>
          <div className="pill">Works with Boulevard, Zenoti, Jane, Mangomint, PatientNow</div>
          <div className="pill">You pay on recovered revenue</div>
        </div>
        <Link href="/" className="cta-btn" style={{ textDecoration: "none", display: "inline-block" }}>Start the walkthrough →</Link>
        <div className="welcome__grid">
          {CARDS.map((c) => (
            <Link key={c.href} href={c.href} className="welcome__card" style={{ textDecoration: "none", color: "inherit" }}>
              <div className="welcome__card-icon"><i className={`ti ${c.icon}`} /></div>
              <div className="welcome__card-title">{c.title}</div>
              <div className="welcome__card-text">{c.text}</div>
            </Link>
          ))}
        </div>
      </div>
    </section>
  );
}
