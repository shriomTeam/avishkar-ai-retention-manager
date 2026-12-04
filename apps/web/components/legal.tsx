import Link from "next/link";
import "../app/landing/landing.css";
import "../app/legal.css";

export const SUPPORT_EMAIL = "shriom.tyagi@avishkar.app";
export const LEGAL_UPDATED = "3 December 2026";

/* Shared frame for the public Privacy policy and Terms pages. No data, no client code. */
export function LegalPage({ title, intro, children }: { title: string; intro: string; children: React.ReactNode }) {
  return (
    <div className="lp legal">
      <header style={{ borderBottom: "1px solid #e8e8e8", background: "#fff" }}>
        <div className="lp-wrap" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16, minHeight: 72 }}>
          <Link href="/" style={{ display: "flex", alignItems: "center", gap: 10 }} aria-label="Avishkar home">
            <span className="legal__mark">∞</span>
            <span style={{ fontSize: 19, fontWeight: 600, letterSpacing: "-.01em" }}>avishkar</span>
          </Link>
          <Link className="lp-link" href="/">Back to home</Link>
        </div>
      </header>
      <main className="legal__main">
        <div className="legal__wrap">
          <div className="lp-eyebrow">Legal</div>
          <h1 className="legal__h1">{title}</h1>
          <p className="legal__meta">Last updated {LEGAL_UPDATED}</p>
          <p className="legal__intro">{intro}</p>
          {children}
          <p className="legal__contact">
            Questions? Write to <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>.
          </p>
        </div>
      </main>
      <footer className="legal__foot">
        <div className="lp-wrap" style={{ display: "flex", flexWrap: "wrap", gap: "12px 32px", justifyContent: "space-between" }}>
          <span>© 2026 Avishkar. All rights reserved.</span>
          <nav aria-label="Legal" style={{ display: "flex", gap: 24 }}>
            <Link href="/privacy">Privacy policy</Link>
            <Link href="/terms">Terms of service</Link>
            <a href={`mailto:${SUPPORT_EMAIL}`}>Contact</a>
          </nav>
        </div>
      </footer>
    </div>
  );
}

export function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section id={id} className="legal__sec">
      <h2>{title}</h2>
      {children}
    </section>
  );
}
