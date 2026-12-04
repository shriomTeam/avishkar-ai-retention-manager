import type { Metadata } from "next";
import Link from "next/link";
import { Plus_Jakarta_Sans, Instrument_Serif, Geist_Mono } from "next/font/google";
import "./landing.css";
import LandingFx from "./fx";

const jakarta = Plus_Jakarta_Sans({ subsets: ["latin"], weight: ["400", "500", "600", "700", "800"], display: "swap", variable: "--font-jakarta" });
const serif = Instrument_Serif({ subsets: ["latin"], weight: "400", style: "italic", display: "swap", variable: "--font-serif" });
const mono = Geist_Mono({ subsets: ["latin"], weight: ["500", "600"], display: "swap", variable: "--font-mono" });
const fonts = `${jakarta.variable} ${serif.variable} ${mono.variable}`;

export const metadata: Metadata = {
  title: { absolute: "Avishkar — AI retention manager for medspas" },
  description: "Avishkar watches every patient in your practice management system, decides the right next step, and drafts the outreach. Your team approves in about ten minutes a day.",
};

// Static page: no data, no client code. Copy that is still open is in [SQUARE BRACKETS].
export default function LandingPage() {
  return (
    <>
      <LandingFx />
      <div className={`lp ${fonts}`} style={{ width: "100%", background: "#fff" }}>
      <a className="lp-skip" href="#main">Skip to content</a>
      <div className="lp-prog" aria-hidden="true"></div>

      <header className="lp-nav">
        <div className="lp-pill">
          <a href="#top" style={{ display: "flex", alignItems: "center", gap: "10px" }} aria-label="Avishkar home">
            <span style={{ width: "34px", height: "34px", borderRadius: "10px", background: "#b8f76a", color: "#0a0a0a", display: "flex", alignItems: "center", justifyContent: "center", fontSize: "20px", fontWeight: "600" }}>∞</span>
            <span style={{ fontSize: "19px", fontWeight: "600", letterSpacing: "-.02em" }}>avishkar</span>
          </a>
          <nav className="lp-navlinks" aria-label="Primary">
            <a href="#how">How it works</a>
            <a href="#product">Product</a>
            <a href="#brand">Why Avishkar</a>
            <a href="#security">Security</a>
            <a href="#pricing">Pricing</a>
            <a href="#faq">FAQ</a>
          </nav>
          <Link className="lp-gbtn lp-gbtn--light lp-gbtn--sm" href="/login">
            <span className="lp-gdot"><svg width="15" height="15" viewBox="0 0 48 48" aria-hidden="true"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.5 5.8c4.4-4.1 7.1-10.1 7.1-17.5z"/><path fill="#FBBC05" d="M10.5 28.7A14.5 14.5 0 0 1 9.5 24c0-1.6.3-3.2.8-4.7l-7.9-6.1A24 24 0 0 0 0 24c0 3.9.9 7.5 2.6 10.8l7.9-6.1z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.5-5.8c-2.1 1.4-4.9 2.3-8.4 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z"/></svg></span>
            <span>Sign in<span className="lp-hide-sm"> with Google</span></span>
          </Link>
        </div>
      </header>

      <main id="main">

      <section id="top" className="lp-hero">
        <div className="lp-glow" aria-hidden="true"></div>
        <div className="lp-wrap" style={{ display: "flex", flexDirection: "column", alignItems: "center", textAlign: "center", gap: "28px" }}>
          <div className="lp-badge lp-hin lp-hin-1"><span className="lp-ping"></span>AI retention manager for medspas</div>
          <h1 className="lp-h1"><span className="lp-w" style={{ "--i": "0" } as React.CSSProperties}>Bring</span> <span className="lp-w" style={{ "--i": "1" } as React.CSSProperties}>back</span> <span className="lp-w" style={{ "--i": "2" } as React.CSSProperties}>the</span> <span className="lp-w" style={{ "--i": "3" } as React.CSSProperties}>patients</span> <span className="lp-w" style={{ "--i": "4" } as React.CSSProperties}>who</span> <span className="lp-w lp-ser" style={{ "--i": "5" } as React.CSSProperties}>quietly</span> <span className="lp-w lp-ser" style={{ "--i": "6" } as React.CSSProperties}>stopped</span> <span className="lp-w lp-ser" style={{ "--i": "7" } as React.CSSProperties}>booking.</span></h1>
          <p className="lp-lead lp-hin lp-hin-2" style={{ maxWidth: "640px" }}>Avishkar watches every patient in your practice management system, decides the right next step for each one, and drafts the outreach. Your team approves it in about ten minutes a day.</p>
          <div className="lp-hin lp-hin-3" style={{ display: "flex", flexWrap: "wrap", gap: "14px", justifyContent: "center", marginTop: "4px" }}>
            <Link className="lp-gbtn lp-gbtn--light" href="/login">
              <span className="lp-gdot"><svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.5 5.8c4.4-4.1 7.1-10.1 7.1-17.5z"/><path fill="#FBBC05" d="M10.5 28.7A14.5 14.5 0 0 1 9.5 24c0-1.6.3-3.2.8-4.7l-7.9-6.1A24 24 0 0 0 0 24c0 3.9.9 7.5 2.6 10.8l7.9-6.1z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.5-5.8c-2.1 1.4-4.9 2.3-8.4 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z"/></svg></span>
              <span>Continue with Google</span>
            </Link>
            <a className="lp-btn-ghost" href="#how">See how it works</a>
          </div>
          <p className="lp-hin lp-hin-4" style={{ fontSize: "14px", color: "#9d9d99" }}>One-click sign-in. We only request your name and email from Google.</p>
          <ul className="lp-hin lp-hin-5" style={{ listStyle: "none", margin: "0", padding: "0", display: "flex", flexWrap: "wrap", gap: "10px 26px", justifyContent: "center", fontSize: "14px", fontWeight: "500", color: "#d4d4d0" }}>
            <li style={{ display: "flex", alignItems: "center", gap: "8px" }}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>HIPAA BAA</li>
            <li style={{ display: "flex", alignItems: "center", gap: "8px" }}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>TCPA consent tracking</li>
            <li style={{ display: "flex", alignItems: "center", gap: "8px" }}><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>Every message logged</li>
          </ul>
        </div>

        <div className="lp-wrap" style={{ position: "relative", zIndex: "1" }}>
          <div className="lp-mockwrap">
            <div className="lp-chipf lp-chipf--toast" aria-hidden="true">
              <span style={{ width: "30px", height: "30px", borderRadius: "50%", background: "#E8F5E9", border: "1px solid #B8D4BB", display: "flex", alignItems: "center", justifyContent: "center", flexShrink: "0" }}><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#3B6D11" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg></span>
              <span style={{ display: "flex", flexDirection: "column", lineHeight: "1.3", textAlign: "left" }}><span style={{ fontSize: "13px", fontWeight: "600" }}>New booking</span><span style={{ fontSize: "12px", color: "#5b5b57" }}>Emma Thompson replied · Friday</span></span>
            </div>
            <div className="lp-chipf lp-chipf--badge" aria-hidden="true">
              <span style={{ width: "30px", height: "30px", borderRadius: "50%", background: "#0a0a0a", display: "flex", alignItems: "center", justifyContent: "center", flexShrink: "0" }}><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3z"/><path d="M9 12l2 2 4-4"/></svg></span>
              <span style={{ display: "flex", flexDirection: "column", lineHeight: "1.3", textAlign: "left" }}><span style={{ fontSize: "13px", fontWeight: "600" }}>HIPAA BAA signed</span><span style={{ fontSize: "12px", color: "#5b5b57" }}>Audit log on</span></span>
            </div>
            <div className="lp-mock" role="img" aria-label="Preview of the Avishkar Today screen with a list of patient actions awaiting approval">
              <div className="lp-mock-side" aria-hidden="true">
                <div style={{ display: "flex", alignItems: "center", gap: "8px", padding: "0 6px 14px" }}><span style={{ width: "24px", height: "24px", borderRadius: "7px", background: "#0a0a0a", color: "#b8f76a", display: "flex", alignItems: "center", justifyContent: "center", fontSize: "14px" }}>∞</span><span style={{ fontSize: "14px", fontWeight: "600" }}>avishkar</span></div>
                <span className="lp-it lp-on">Today</span><span className="lp-it">At-risk patients</span><span className="lp-it">Dormant patients</span><span className="lp-it">Reports</span><span className="lp-it">Audit log</span><span className="lp-it">Connections</span>
              </div>
              <div className="lp-mock-main" aria-hidden="true">
                <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "flex-start", gap: "10px", textAlign: "left" }}>
                  <div><div style={{ fontSize: "22px", fontWeight: "600", letterSpacing: "-.02em" }}>8 patients need you today</div><div style={{ fontSize: "13px", color: "#5b5b57", marginTop: "2px" }}>24 waiting for approval · 12 completed yesterday</div></div>
                  <div style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "12px", color: "#3B6D11", fontWeight: "600", background: "#E8F5E9", border: "1px solid #B8D4BB", padding: "5px 12px", borderRadius: "999px" }}><span className="lp-ping" style={{ background: "#3B6D11" }}></span>Synced with Boulevard</div>
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(230px,100%),1fr))", gap: "12px", textAlign: "left" }}>
                  <div style={{ background: "#FFF8DC", border: "1px solid #E8DCA8", borderRadius: "16px", padding: "16px", display: "flex", flexDirection: "column", gap: "10px" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px" }}><div><div style={{ fontSize: "14px", fontWeight: "600", color: "#2C2C2A" }}>Priya Sharma</div><div style={{ fontSize: "12px", color: "#5F5E5A" }}>Botox · overdue by 23 days</div></div><span style={{ fontSize: "11px", fontWeight: "600", padding: "3px 9px", borderRadius: "999px", background: "#A32D2D", color: "#fff" }}>Critical</span></div>
                    <div style={{ fontSize: "13px", color: "#2C2C2A", lineHeight: "1.45" }}>Message from Dr. Patel: offer Wednesday 3pm</div>
                    <div style={{ background: "#FDFBE8", borderRadius: "8px", padding: "9px", fontSize: "12px", fontStyle: "italic", color: "#444441", lineHeight: "1.5" }}>&quot;Hi Priya, Dr. Patel here. It&apos;s been a while since your last touch-up…&quot;</div>
                    <div style={{ display: "flex", gap: "8px" }}><span className="lp-sendbtn" style={{ flex: "1", textAlign: "center", fontSize: "13px", fontWeight: "600", padding: "10px", borderRadius: "8px", background: "#0a0a0a", color: "#fff" }}><span className="lp-send-a">Approve &amp; send</span><span className="lp-send-b">✓ Sent to Priya</span></span><span style={{ fontSize: "13px", padding: "10px 14px", borderRadius: "8px", border: "1px solid #E8DCA8", color: "#5F5E5A" }}>Edit</span></div>
                  </div>
                  <div className="lp-fl-a" style={{ background: "#E8F5E9", border: "1px solid #B8D4BB", borderRadius: "16px", padding: "16px", display: "flex", flexDirection: "column", gap: "10px" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px" }}><div><div style={{ fontSize: "14px", fontWeight: "600", color: "#173404" }}>Maria Rodriguez</div><div style={{ fontSize: "12px", color: "#3B6D11" }}>Happy filler patient · 4 visits</div></div><span style={{ fontSize: "11px", fontWeight: "600", padding: "3px 9px", borderRadius: "999px", background: "#3B6D11", color: "#fff" }}>Growth</span></div>
                    <div style={{ fontSize: "13px", color: "#173404", lineHeight: "1.45" }}>Request Google review + referral ask</div>
                    <div style={{ background: "#DCEDC8", borderRadius: "8px", padding: "9px", fontSize: "12px", fontStyle: "italic", color: "#173404", lineHeight: "1.5" }}>&quot;Maria, so glad you loved your treatment last week!…&quot;</div>
                    <div style={{ display: "flex", gap: "8px" }}><span style={{ flex: "1", textAlign: "center", fontSize: "13px", fontWeight: "600", padding: "10px", borderRadius: "8px", background: "#0a0a0a", color: "#fff" }}>Approve &amp; send</span><span style={{ fontSize: "13px", padding: "10px 14px", borderRadius: "8px", border: "1px solid #97C459", color: "#3B6D11" }}>Edit</span></div>
                  </div>
                  <div className="lp-fl-b" style={{ background: "#FFE4E1", border: "1px solid #F0C1BC", borderRadius: "16px", padding: "16px", display: "flex", flexDirection: "column", gap: "10px" }}>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px" }}><div><div style={{ fontSize: "14px", fontWeight: "600", color: "#4A1B0C" }}>Sarah Mitchell</div><div style={{ fontSize: "12px", color: "#993C1D" }}>Complaint last visit · 60 days silent</div></div><span style={{ fontSize: "11px", fontWeight: "600", padding: "3px 9px", borderRadius: "999px", background: "#712B13", color: "#fff" }}>Recovery</span></div>
                    <div style={{ fontSize: "13px", color: "#4A1B0C", lineHeight: "1.45" }}>Personal call from Dr. Patel · script ready</div>
                    <div style={{ background: "#FAECE7", borderRadius: "8px", padding: "9px", fontSize: "12px", color: "#4A1B0C", lineHeight: "1.5" }}><b>Context:</b> mentioned provider was rushed. Offer a complimentary consult.</div>
                    <div style={{ display: "flex", gap: "8px" }}><span style={{ flex: "1", textAlign: "center", fontSize: "13px", fontWeight: "600", padding: "10px", borderRadius: "8px", background: "#0a0a0a", color: "#fff" }}>Mark as called</span><span style={{ fontSize: "13px", padding: "10px 14px", borderRadius: "8px", border: "1px solid #F0997B", color: "#993C1D" }}>Script</span></div>
                  </div>
                </div>
              </div>
            </div>
          </div>
          <p style={{ textAlign: "center", fontSize: "12px", color: "#8a8a86", marginTop: "-6px", paddingBottom: "28px", position: "relative", zIndex: "2" }}>Sample workspace with demo patients.</p>
        </div>
      </section>

      <section className="lp-marq" aria-label="Compliance and supported systems">
        <div className="lp-track">
          <div className="lp-set"><span>HIPAA BAA</span><span>TCPA consent tracking</span><span>CAN-SPAM email</span><span>Full audit log</span><span>Boulevard</span><span>Zenoti</span><span>Mangomint</span><span>Jane App</span><span>PatientNow</span><span>Nextech</span><span>Aesthetic Record</span></div>
          <div className="lp-set" aria-hidden="true"><span>HIPAA BAA</span><span>TCPA consent tracking</span><span>CAN-SPAM email</span><span>Full audit log</span><span>Boulevard</span><span>Zenoti</span><span>Mangomint</span><span>Jane App</span><span>PatientNow</span><span>Nextech</span><span>Aesthetic Record</span></div>
        </div>
      </section>

      <section className="lp-sec">
        <div className="lp-wrap">
          <div className="lp-rv" style={{ maxWidth: "780px", display: "flex", flexDirection: "column", gap: "18px" }}>
            <div className="lp-eyebrow">The quiet leak</div>
            <h2 className="lp-h2">Patients rarely say goodbye. They just <span className="lp-ser">stop rebooking.</span></h2>
            <p className="lp-fill"><span>Every</span> <span>treatment</span> <span>has</span> <span>a</span> <span>natural</span> <span>return</span> <span>window.</span> <span>When</span> <span>it</span> <span>passes</span> <span>without</span> <span>a</span> <span>booking,</span> <span>the</span> <span>front</span> <span>desk</span> <span>is</span> <span>usually</span> <span>too</span> <span>busy</span> <span>to</span> <span>notice.</span> <span>Avishkar</span> <span>is</span> <span>the</span> <span>teammate</span> <span>whose</span> <span>whole</span> <span>job</span> <span>is</span> <span>noticing.</span></p>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(300px,100%),1fr))", gap: "20px", marginTop: "56px" }}>
            <div className="lp-card lp-card--hover lp-rv" style={{ padding: "32px", display: "flex", flexDirection: "column", gap: "14px" }}>
              <div className="lp-num">01</div>
              <h3 style={{ fontSize: "22px", letterSpacing: "-.02em", fontWeight: "600" }}>Overdue goes unseen</h3>
              <p style={{ fontSize: "16px", lineHeight: "1.65" }} className="lp-muted">A Botox patient who is three weeks late looks identical to one who is on time, until you check every chart by hand.</p>
            </div>
            <div className="lp-card lp-card--hover lp-rv lp-rv2" style={{ padding: "32px", display: "flex", flexDirection: "column", gap: "14px" }}>
              <div className="lp-num">02</div>
              <h3 style={{ fontSize: "22px", letterSpacing: "-.02em", fontWeight: "600" }}>Prepaid sessions expire</h3>
              <p style={{ fontSize: "16px", lineHeight: "1.65" }} className="lp-muted">Patients pay for packages and forget to use them. You lose the visit, and they lose a reason to trust the purchase.</p>
            </div>
            <div className="lp-card lp-card--hover lp-rv lp-rv3" style={{ padding: "32px", display: "flex", flexDirection: "column", gap: "14px" }}>
              <div className="lp-num">03</div>
              <h3 style={{ fontSize: "22px", letterSpacing: "-.02em", fontWeight: "600" }}>Follow-up loses to the front desk</h3>
              <p style={{ fontSize: "16px", lineHeight: "1.65" }} className="lp-muted">Check-ins, calls and consults come first. Win-back messages are always next week&apos;s job, so they never get sent.</p>
            </div>
          </div>
        </div>
      </section>

      <section id="how" className="lp-sec lp-surface">
        <div className="lp-wrap">
          <div className="lp-story">
          <div className="lp-story-left">
            <div className="lp-eyebrow">How it works</div>
            <h2 className="lp-h2">Three steps. <span className="lp-ser">You keep the last one.</span></h2>
            <p className="lp-lead">Avishkar does the noticing and the drafting. Your team keeps the final say on everything that reaches a patient.</p>
            <Link className="lp-gbtn" href="/login" style={{ alignSelf: "flex-start", marginTop: "6px" }}>
              <span className="lp-gdot"><svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.5 5.8c4.4-4.1 7.1-10.1 7.1-17.5z"/><path fill="#FBBC05" d="M10.5 28.7A14.5 14.5 0 0 1 9.5 24c0-1.6.3-3.2.8-4.7l-7.9-6.1A24 24 0 0 0 0 24c0 3.9.9 7.5 2.6 10.8l7.9-6.1z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.5-5.8c-2.1 1.4-4.9 2.3-8.4 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z"/></svg></span>
              <span>Continue with Google</span>
            </Link>
          </div>
          <div className="lp-story-right">
            <div className="lp-step">
              <div className="lp-stepnum">1</div>
              <h3 style={{ fontSize: "21px", letterSpacing: "-.02em", fontWeight: "600" }}>Connect your system</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.65" }} className="lp-muted">Link Boulevard, Zenoti, Jane, Mangomint or another PMS, or upload a CSV. Avishkar reads visits, treatments, packages and spend, then keeps syncing.</p>
              <div className="lp-mini"><span>Boulevard</span><span>Zenoti</span><span>Jane App</span><span>CSV</span></div>
            </div>
            <div className="lp-step">
              <div className="lp-stepnum">2</div>
              <h3 style={{ fontSize: "21px", letterSpacing: "-.02em", fontWeight: "600" }}>It picks the action for each patient</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.65" }} className="lp-muted">Not one blast to everyone. A text for the overdue regular, a call task for the unhappy patient, a review request for the delighted one, a membership pitch at the right moment.</p>
              <div className="lp-mini"><span>Reminder</span><span>Review ask</span><span>Call task</span><span>Membership</span></div>
            </div>
            <div className="lp-step">
              <div className="lp-stepnum">3</div>
              <h3 style={{ fontSize: "21px", letterSpacing: "-.02em", fontWeight: "600" }}>Your team approves in one click</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.65" }} className="lp-muted">Each draft appears as a note in your daily list. Approve, edit or skip. Nothing is sent without a person saying yes, and every decision is recorded.</p>
              <div className="lp-mini"><span>Approve</span><span>Edit</span><span>Skip</span><span>Logged</span></div>
            </div>
          </div>
          </div>
        </div>
      </section>

      <section id="product" className="lp-sec">
        <div className="lp-wrap">
          <div className="lp-rv" style={{ maxWidth: "780px", display: "flex", flexDirection: "column", gap: "18px" }}>
            <div className="lp-eyebrow">What you get</div>
            <h2 className="lp-h2">One calm daily list, backed by <span className="lp-ser">the numbers that matter.</span></h2>
          </div>

          <div className="lp-bento" style={{ marginTop: "56px" }}>

            <div className="lp-bc lp-b4 lp-rv">
              <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                <div className="lp-eyebrow">Today</div>
                <h3>A short list of patients, not another dashboard to decode.</h3>
                <p className="lp-d">Each note shows who the patient is, why they surfaced, the action Avishkar recommends and the exact message it would send. Colour tells you the kind of conversation at a glance.</p>
              </div>
              <div className="lp-notes4">
                <div className="lp-slide" style={{ background: "#FFF8DC", border: "1px solid #E8DCA8", borderRadius: "16px", padding: "16px", display: "flex", flexDirection: "column", gap: "6px" }}><div style={{ fontSize: "12px", fontWeight: "600", color: "#5F5E5A", textTransform: "uppercase", letterSpacing: ".05em" }}>Standard</div><div style={{ fontSize: "15px", fontWeight: "600", color: "#2C2C2A" }}>Regular is overdue</div><div style={{ fontSize: "13px", lineHeight: "1.5", color: "#5F5E5A" }}>A reminder with a booking link, timed to their usual cycle.</div></div>
                <div className="lp-slide lp-slide2" style={{ background: "#E8F5E9", border: "1px solid #B8D4BB", borderRadius: "16px", padding: "16px", display: "flex", flexDirection: "column", gap: "6px" }}><div style={{ fontSize: "12px", fontWeight: "600", color: "#3B6D11", textTransform: "uppercase", letterSpacing: ".05em" }}>Growth</div><div style={{ fontSize: "15px", fontWeight: "600", color: "#173404" }}>Happy patient</div><div style={{ fontSize: "13px", lineHeight: "1.5", color: "#3B6D11" }}>Ask for a Google review or a referral while it&apos;s fresh.</div></div>
                <div className="lp-slide lp-slide3" style={{ background: "#FFE4E1", border: "1px solid #F0C1BC", borderRadius: "16px", padding: "16px", display: "flex", flexDirection: "column", gap: "6px" }}><div style={{ fontSize: "12px", fontWeight: "600", color: "#993C1D", textTransform: "uppercase", letterSpacing: ".05em" }}>Recovery</div><div style={{ fontSize: "15px", fontWeight: "600", color: "#4A1B0C" }}>Patient had a bad visit</div><div style={{ fontSize: "13px", lineHeight: "1.5", color: "#993C1D" }}>A personal call with a script and context already prepared.</div></div>
                <div className="lp-slide lp-slide4" style={{ background: "#E3F2FD", border: "1px solid #B5D4F4", borderRadius: "16px", padding: "16px", display: "flex", flexDirection: "column", gap: "6px" }}><div style={{ fontSize: "12px", fontWeight: "600", color: "#185FA5", textTransform: "uppercase", letterSpacing: ".05em" }}>Upsell</div><div style={{ fontSize: "15px", fontWeight: "600", color: "#042C53" }}>Ready for a membership</div><div style={{ fontSize: "13px", lineHeight: "1.5", color: "#185FA5" }}>A prompt for the front desk to pitch it at check-in.</div></div>
              </div>
            </div>

            <div className="lp-bc lp-b2 lp-rv lp-rv2">
              <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                <div className="lp-eyebrow">At-risk patients</div>
                <h3>Reach patients while they&apos;re still yours.</h3>
                <p className="lp-d">Avishkar scores every active patient on the signals that come before a lapse, with the reason in plain words.</p>
              </div>
              <div style={{ marginTop: "auto" }}>
                <div className="lp-row"><div className="lp-top"><span style={{ fontSize: "15px", fontWeight: "600" }}>Emma Thompson</span><span style={{ fontSize: "12px", fontWeight: "600", color: "#A32D2D" }}>92 · Critical</span></div><div className="lp-meter"><i style={{ width: "92%", background: "#A32D2D" }}></i></div><span style={{ fontSize: "12px", color: "#5b5b57" }}>Spend down 40%, missed last 2 reminders</span></div>
                <div className="lp-row"><div className="lp-top"><span style={{ fontSize: "15px", fontWeight: "600" }}>Sophia Williams</span><span style={{ fontSize: "12px", fontWeight: "600", color: "#854F0B" }}>81 · High</span></div><div className="lp-meter"><i style={{ width: "81%", background: "#854F0B" }}></i></div><span style={{ fontSize: "12px", color: "#5b5b57" }}>Two cancellations in a row</span></div>
                <div className="lp-row"><div className="lp-top"><span style={{ fontSize: "15px", fontWeight: "600" }}>Charlotte Miller</span><span style={{ fontSize: "12px", fontWeight: "600", color: "#5F5E5A" }}>54 · Watch</span></div><div className="lp-meter"><i style={{ width: "54%", background: "#5F5E5A" }}></i></div><span style={{ fontSize: "12px", color: "#5b5b57" }}>Cadence slowing, still engaging</span></div>
              </div>
            </div>

            <div className="lp-bc lp-b2 lp-rv">
              <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                <div className="lp-eyebrow">Dormant patients</div>
                <h3>Win back lapsed patients, most valuable first.</h3>
                <p className="lp-d">Everyone who has gone quiet, ranked by what they are worth, with history and unused sessions beside each name.</p>
              </div>
              <div style={{ marginTop: "auto" }}>
                <div className="lp-row lp-slide"><div className="lp-top"><span style={{ fontSize: "15px", fontWeight: "600" }}>Grace Anderson</span><span style={{ fontSize: "15px", fontWeight: "600" }}>$6,840</span></div><span style={{ fontSize: "12px", color: "#5b5b57" }}>Botox + filler · 18 visits · 92 days silent</span></div>
                <div className="lp-row lp-slide lp-slide2"><div className="lp-top"><span style={{ fontSize: "15px", fontWeight: "600" }}>Zoe Taylor</span><span style={{ fontSize: "15px", fontWeight: "600" }}>$3,780</span></div><span style={{ fontSize: "12px", color: "#5b5b57" }}>Botox regular · Dr. Patel · 145 days silent</span></div>
                <div className="lp-row lp-slide lp-slide3"><div className="lp-top"><span style={{ fontSize: "15px", fontWeight: "600" }}>Lily Martinez</span><span style={{ fontSize: "15px", fontWeight: "600" }}>$2,100</span></div><span style={{ fontSize: "12px", color: "#5b5b57" }}>Laser package · 3 unredeemed sessions</span></div>
              </div>
            </div>

            <div className="lp-bc lp-b4 lp-rv lp-rv2">
              <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                <div className="lp-eyebrow">Reports</div>
                <h3>See exactly what Avishkar earned you.</h3>
                <p className="lp-d">Revenue recovered, bookings generated and reply rates, broken down by treatment, provider and type of outreach.</p>
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: "24px 40px" }}>
                <div className="lp-stat"><b><span className="lp-cv">41</span><span className="lp-cnt lp-c41" aria-hidden="true"></span></b><span className="lp-l">Patients recovered</span></div>
                <div className="lp-stat"><b><span className="lp-cv">63</span><span className="lp-cnt lp-c63" aria-hidden="true"></span></b><span className="lp-l">Bookings generated</span></div>
                <div className="lp-stat"><b><span className="lp-cv">487</span><span className="lp-cnt lp-c487" aria-hidden="true"></span></b><span className="lp-l">Messages sent</span></div>
              </div>
              <div>
                <div className="lp-chart" role="img" aria-label="Bookings recovered per week rising from 6 to 22 over six weeks">
                  <div><span style={{ fontSize: "12px", fontWeight: "600" }}>6</span><div className="lp-bar" style={{ height: "26%" }}></div></div>
                  <div><span style={{ fontSize: "12px", fontWeight: "600" }}>9</span><div className="lp-bar" style={{ height: "40%" }}></div></div>
                  <div><span style={{ fontSize: "12px", fontWeight: "600" }}>11</span><div className="lp-bar" style={{ height: "50%" }}></div></div>
                  <div><span style={{ fontSize: "12px", fontWeight: "600" }}>14</span><div className="lp-bar" style={{ height: "63%" }}></div></div>
                  <div><span style={{ fontSize: "12px", fontWeight: "600" }}>18</span><div className="lp-bar" style={{ height: "81%" }}></div></div>
                  <div><span style={{ fontSize: "12px", fontWeight: "600" }}>22</span><div className="lp-bar lp-hi" style={{ height: "100%" }}></div></div>
                </div>
                <div style={{ display: "flex", justifyContent: "space-between", fontSize: "12px", marginTop: "8px" }} className="lp-muted"><span>Bookings per week · demo data</span><span>This week</span></div>
              </div>
            </div>

          </div>
        </div>
      </section>

      <section className="lp-kin" aria-label="Notice, reach out, welcome back. Retention is a loop.">
        <div className="lp-kin-row" aria-hidden="true"><span>Notice</span><i>→</i><span className="lp-o">Reach out</span><i>→</i><span>Welcome back</span><i>→</i><span className="lp-o">Notice again</span><i>→</i><span>Reach out</span></div>
        <div className="lp-kin-row lp-r2" aria-hidden="true"><span>Retention is a loop</span><i>∞</i><span className="lp-o">Retention is a loop</span><i>∞</i><span>Retention is a loop</span><i>∞</i><span className="lp-o">Retention is a loop</span></div>
      </section>

      <section id="brand" className="lp-sec lp-dark">
        <div className="lp-wrap">
          <div style={{ display: "flex", flexWrap: "wrap", gap: "clamp(40px,6vw,80px)", alignItems: "center" }}>
            <div className="lp-rv" style={{ flex: "1 1 420px", minWidth: "0", display: "flex", flexDirection: "column", gap: "20px" }}>
              <div className="lp-eyebrow">The name</div>
              <h2 className="lp-h2">Avishkar is a Hindi word for <span className="lp-ser" style={{ color: "#b8f76a" }}>invention.</span></h2>
              <p className="lp-lead">We named it for the idea behind it: retention shouldn&apos;t be a chore your team never gets to. It should be something carefully invented once, then done well, every single day.</p>
              <p className="lp-lead">The ∞ in our mark is the point. Retention is a loop, not a campaign: notice, reach out, welcome back, notice again.</p>
            </div>
            <div className="lp-rv lp-rv2" style={{ flex: "1 1 380px", minWidth: "0" }}>
              <div className="lp-infwrap">
                <svg viewBox="0 0 450 200" fill="none" role="img" aria-label="An infinity symbol drawing itself">
                  <path className="lp-inf-under" d="M100 100C100 70 125 50 150 50C205 50 245 150 300 150C330 150 350 127 350 100C350 73 330 50 300 50C245 50 205 150 150 150C125 150 100 130 100 100Z" strokeWidth="10" strokeLinecap="round" strokeLinejoin="round"/>
                  <path className="lp-inf-draw" pathLength="1" d="M100 100C100 70 125 50 150 50C205 50 245 150 300 150C330 150 350 127 350 100C350 73 330 50 300 50C245 50 205 150 150 150C125 150 100 130 100 100Z" strokeWidth="10" strokeLinecap="round" strokeLinejoin="round"/>
                  <circle className="lp-inf-dot" cx="0" cy="0" r="7"/>
                </svg>
              </div>
            </div>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(260px,100%),1fr))", gap: "20px", marginTop: "72px" }}>
            <div className="lp-pillar lp-rv">
              <svg className="lp-ic" width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2"/></svg>
              <h3>Specific, not spammy</h3>
              <p>Every patient gets the action that fits them, not the same blast as everyone else.</p>
            </div>
            <div className="lp-pillar lp-rv lp-rv2">
              <svg className="lp-ic" width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M17 20v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2"/><circle cx="10" cy="7" r="4"/><path d="M16 11l2 2 4-4"/></svg>
              <h3>People decide</h3>
              <p>AI drafts. Your team approves. Sensitive moments go to a person, not a bot.</p>
            </div>
            <div className="lp-pillar lp-rv lp-rv3">
              <svg className="lp-ic" width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/></svg>
              <h3>Paid on proof</h3>
              <p>You pay when patients come back, and the audit log shows exactly how.</p>
            </div>
          </div>
        </div>
      </section>

      <section className="lp-sec lp-surface">
        <div className="lp-wrap">
          <div className="lp-rv" style={{ maxWidth: "780px", display: "flex", flexDirection: "column", gap: "18px" }}>
            <div className="lp-eyebrow">Built for patient trust</div>
            <h2 className="lp-h2">Nothing reaches a patient <span className="lp-ser">unless your team says so.</span></h2>
            <p className="lp-lead" style={{ maxWidth: "640px" }}>Medspa patients trust you with their face and their data. Avishkar is designed to be cautious by default.</p>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(260px,100%),1fr))", gap: "20px", marginTop: "56px" }}>
            <div className="lp-card lp-card--hover lp-rv" style={{ padding: "32px", display: "flex", flexDirection: "column", gap: "14px" }}>
              <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#0a0a0a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l3 3 5-6"/></svg>
              <h3 style={{ fontSize: "20px", fontWeight: "600", letterSpacing: "-.015em" }}>You approve every message</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.65" }} className="lp-muted">Approve as drafted, edit, or skip. Your team&apos;s edits are tracked so drafts keep getting closer to how you speak.</p>
            </div>
            <div className="lp-card lp-card--hover lp-rv lp-rv2" style={{ padding: "32px", display: "flex", flexDirection: "column", gap: "14px" }}>
              <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#0a0a0a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>
              <h3 style={{ fontSize: "20px", fontWeight: "600", letterSpacing: "-.015em" }}>Sensitive cases go to a person</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.65" }} className="lp-muted">Complaints become call tasks for your provider. If a patient asks something Avishkar can&apos;t answer, such as pricing it doesn&apos;t have, it escalates instead of guessing.</p>
            </div>
            <div className="lp-card lp-card--hover lp-rv lp-rv3" style={{ padding: "32px", display: "flex", flexDirection: "column", gap: "14px" }}>
              <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#0a0a0a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3z"/></svg>
              <h3 style={{ fontSize: "20px", fontWeight: "600", letterSpacing: "-.015em" }}>Consent is checked first</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.65" }} className="lp-muted">If a patient&apos;s text consent has expired or they&apos;ve opted out, Avishkar holds the message and flags that they need to re-opt in.</p>
            </div>
          </div>
        </div>
      </section>

      <section className="lp-sec">
        <div className="lp-wrap" style={{ display: "flex", flexWrap: "wrap", gap: "clamp(36px,6vw,80px)", alignItems: "center" }}>
          <div className="lp-rv" style={{ flex: "1 1 360px", minWidth: "0", display: "flex", flexDirection: "column", gap: "18px" }}>
            <div className="lp-eyebrow">Works with your stack</div>
            <h2 className="lp-h2">Keep the system <span className="lp-ser">you already use.</span></h2>
            <p className="lp-lead">Avishkar connects to your PMS and keeps syncing, so there is no second place to enter patients. Send outreach by SMS, email or WhatsApp, or turn it into a call task for the front desk.</p>
          </div>
          <div style={{ flex: "1 1 480px", minWidth: "0", display: "flex", flexDirection: "column", gap: "20px" }}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(140px,100%),1fr))", gap: "12px" }}>
              <div className="lp-card lp-card--hover lp-rv" style={{ padding: "20px 16px", textAlign: "center", fontSize: "15px", fontWeight: "600" }}>Boulevard</div>
              <div className="lp-card lp-card--hover lp-rv lp-rv2" style={{ padding: "20px 16px", textAlign: "center", fontSize: "15px", fontWeight: "600" }}>Zenoti</div>
              <div className="lp-card lp-card--hover lp-rv lp-rv3" style={{ padding: "20px 16px", textAlign: "center", fontSize: "15px", fontWeight: "600" }}>Mangomint</div>
              <div className="lp-card lp-card--hover lp-rv" style={{ padding: "20px 16px", textAlign: "center", fontSize: "15px", fontWeight: "600" }}>Jane App</div>
              <div className="lp-card lp-card--hover lp-rv lp-rv2" style={{ padding: "20px 16px", textAlign: "center", fontSize: "15px", fontWeight: "600" }}>PatientNow</div>
              <div className="lp-card lp-card--hover lp-rv lp-rv3" style={{ padding: "20px 16px", textAlign: "center", fontSize: "15px", fontWeight: "600" }}>Nextech</div>
              <div className="lp-card lp-card--hover lp-rv" style={{ padding: "20px 16px", textAlign: "center", fontSize: "15px", fontWeight: "600" }}>Aesthetic Record</div>
              <div className="lp-card lp-card--hover lp-rv lp-rv2" style={{ padding: "20px 16px", textAlign: "center", fontSize: "15px", fontWeight: "600", background: "#f6f6f3" }}>CSV upload</div>
            </div>
            <p style={{ fontSize: "14px", lineHeight: "1.5" }} className="lp-muted">Outreach channels: SMS, email, WhatsApp Business and front-desk call tasks.</p>
          </div>
        </div>
      </section>

      <section id="security" className="lp-sec lp-dark">
        <div className="lp-wrap">
          <div className="lp-rv" style={{ maxWidth: "780px", display: "flex", flexDirection: "column", gap: "18px" }}>
            <div className="lp-eyebrow">Security &amp; compliance</div>
            <h2 className="lp-h2">Patient data is handled <span className="lp-ser" style={{ color: "#b8f76a" }}>like patient data.</span></h2>
            <p className="lp-lead">Compliance is part of the product, not a PDF you have to request.</p>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(min(240px,100%),1fr))", gap: "20px", marginTop: "56px" }}>
            <div className="lp-seccard lp-rv">
              <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 3l8 3v6c0 4.5-3.2 8-8 9-4.8-1-8-4.5-8-9V6l8-3z"/><path d="M9 12l2 2 4-4"/></svg>
              <h3 style={{ fontSize: "19px", fontWeight: "600" }}>HIPAA BAA</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.6", color: "#a8a8a8" }}>A business associate agreement is signed and active before patient data flows.</p>
            </div>
            <div className="lp-seccard lp-rv lp-rv2">
              <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M8 10l2.5 2.5L16 7"/></svg>
              <h3 style={{ fontSize: "19px", fontWeight: "600" }}>TCPA consent tracking</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.6", color: "#a8a8a8" }}>Opt-in status is tracked per patient, and texts to anyone without valid consent are held.</p>
            </div>
            <div className="lp-seccard lp-rv lp-rv3">
              <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 9l9 6 9-6"/></svg>
              <h3 style={{ fontSize: "19px", fontWeight: "600" }}>CAN-SPAM compliant email</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.6", color: "#a8a8a8" }}>Email outreach follows CAN-SPAM requirements, including opt-out handling.</p>
            </div>
            <div className="lp-seccard lp-rv lp-rv4">
              <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="#b8f76a" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h6"/></svg>
              <h3 style={{ fontSize: "19px", fontWeight: "600" }}>Full audit log</h3>
              <p style={{ fontSize: "15px", lineHeight: "1.6", color: "#a8a8a8" }}>Every message, approval, reply and escalation is recorded and exportable as CSV or PDF.</p>
            </div>
          </div>
        </div>
      </section>


      <section id="pricing" className="lp-sec">
        <div className="lp-wrap" style={{ display: "flex", flexWrap: "wrap", gap: "clamp(36px,6vw,80px)", alignItems: "center" }}>
          <div className="lp-rv" style={{ flex: "1 1 360px", minWidth: "0", display: "flex", flexDirection: "column", gap: "18px" }}>
            <div className="lp-eyebrow">Pricing</div>
            <h2 className="lp-h2">Pricing is <span className="lp-ser">coming soon.</span></h2>
            <p className="lp-lead">We are finalising simple pricing for medspas. Write to us and we will tell you what to expect while we finish.</p>
          </div>
          <div className="lp-card lp-beam lp-rv lp-rv2" style={{ flex: "1 1 420px", minWidth: "0", padding: "clamp(28px,3.4vw,44px)", display: "flex", flexDirection: "column", gap: "24px", boxShadow: "0 24px 60px rgba(10,10,10,.07)" }}>
            <div>
              <div style={{ fontSize: "14px", fontWeight: "600" }} className="lp-muted">Plans and pricing</div>
              <div style={{ fontSize: "clamp(44px,6vw,64px)", fontWeight: "600", letterSpacing: "-.04em", lineHeight: "1.05", marginTop: "8px" }}>Coming soon</div>
              <div style={{ fontSize: "15px", marginTop: "6px" }} className="lp-muted">Talk to us for early access</div>
            </div>
            <ul style={{ listStyle: "none", margin: "0", padding: "24px 0 0", borderTop: "1px solid #e6e6e2", display: "flex", flexDirection: "column", gap: "14px", fontSize: "15px", lineHeight: "1.5" }}>
              <li className="lp-slide" style={{ display: "flex", gap: "12px" }}><svg className="lp-check" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#3B6D11" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>Daily action list, at-risk scoring and dormant recovery</li>
              <li className="lp-slide lp-slide2" style={{ display: "flex", gap: "12px" }}><svg className="lp-check" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#3B6D11" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>SMS, email, WhatsApp and call-task outreach</li>
              <li className="lp-slide lp-slide3" style={{ display: "flex", gap: "12px" }}><svg className="lp-check" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#3B6D11" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>Reports, audit log and compliance exports</li>
            </ul>
            <a className="lp-gbtn" href="mailto:shriom.tyagi@avishkar.app?subject=Avishkar%20pricing" style={{ alignSelf: "flex-start" }}><span>Email us about pricing</span></a>
          </div>
        </div>
      </section>

      <section id="faq" className="lp-sec lp-surface">
        <div className="lp-wrap" style={{ display: "flex", flexWrap: "wrap", gap: "clamp(36px,6vw,80px)" }}>
          <div className="lp-rv" style={{ flex: "1 1 280px", minWidth: "0", display: "flex", flexDirection: "column", gap: "18px", alignSelf: "flex-start" }}>
            <div className="lp-eyebrow">FAQ</div>
            <h2 className="lp-h2">Questions owners <span className="lp-ser">ask first.</span></h2>
          </div>
          <div className="lp-rv lp-rv2" style={{ flex: "2 1 520px", minWidth: "0", borderTop: "1px solid #e6e6e2" }}>
            <details>
              <summary>Will Avishkar text my patients without my approval?<span className="lp-plus" aria-hidden="true"></span></summary>
              <div className="lp-ans">No. Every message is drafted for your team to approve, edit or skip. Each decision is recorded in the audit log.</div>
            </details>
            <details>
              <summary>Which practice management systems does it work with?<span className="lp-plus" aria-hidden="true"></span></summary>
              <div className="lp-ans">Boulevard, Mangomint, Zenoti, Jane App, PatientNow, Nextech and Aesthetic Record, plus CSV upload for anything else. CSV upload doesn&apos;t sync continuously.</div>
            </details>
            <details>
              <summary>Is it HIPAA compliant?<span className="lp-plus" aria-hidden="true"></span></summary>
              <div className="lp-ans">We sign a HIPAA business associate agreement before patient data is connected. Outreach also follows TCPA consent rules for text messages and CAN-SPAM rules for email.</div>
            </details>
            <details>
              <summary>What happens when a patient replies?<span className="lp-plus" aria-hidden="true"></span></summary>
              <div className="lp-ans">Replies appear in your audit log and daily list. If a patient asks something outside what Avishkar knows, like pricing it doesn&apos;t have, the conversation is escalated to your team.</div>
            </details>
            <details>
              <summary>How do I know what it recovered, and what I owe?<span className="lp-plus" aria-hidden="true"></span></summary>
              <div className="lp-ans">The Reports page shows patients recovered, revenue recovered, bookings and reply rate for any period, broken down by treatment, provider and action type. Pricing is coming soon.</div>
            </details>
            <details>
              <summary>Why is Google the only way to sign in?<span className="lp-plus" aria-hidden="true"></span></summary>
              <div className="lp-ans">It means no new password for your team to manage or reuse. Sign-in is protected by your Google account&apos;s own security, including 2-step verification if you&apos;ve turned it on.</div>
            </details>
          </div>
        </div>
      </section>

      <section id="signin" className="lp-sec lp-dark lp-cta" style={{ textAlign: "center" }}>
        <div className="lp-wrap" style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: "26px" }}>
          <h2 className="lp-h2 lp-rv" style={{ maxWidth: "820px" }}>See who in your practice <span className="lp-ser" style={{ color: "#b8f76a" }}>needs a call this week.</span></h2>
          <p className="lp-lead lp-rv lp-rv2" style={{ maxWidth: "560px" }}>Sign in with Google, connect your PMS, and review your first daily list.</p>
          <Link className="lp-gbtn lp-gbtn--light lp-rv lp-rv3" href="/login" style={{ marginTop: "8px" }}>
            <span className="lp-gdot"><svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true"><path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z"/><path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.5 5.8c4.4-4.1 7.1-10.1 7.1-17.5z"/><path fill="#FBBC05" d="M10.5 28.7A14.5 14.5 0 0 1 9.5 24c0-1.6.3-3.2.8-4.7l-7.9-6.1A24 24 0 0 0 0 24c0 3.9.9 7.5 2.6 10.8l7.9-6.1z"/><path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.5-5.8c-2.1 1.4-4.9 2.3-8.4 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z"/></svg></span>
            <span>Continue with Google</span>
          </Link>
          <p style={{ fontSize: "14px", color: "#9d9d99" }}>We only request your name and email. Nothing is sent to patients until you approve it.</p>
        </div>
      </section>

      </main>

      <footer style={{ padding: "56px 0 40px", background: "#0a0a0a", color: "#fff", borderTop: "1px solid #1f1f1f" }}>
        <div className="lp-wrap" style={{ display: "flex", flexWrap: "wrap", gap: "32px 64px", justifyContent: "space-between" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: "14px", maxWidth: "340px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
              <span style={{ width: "30px", height: "30px", borderRadius: "9px", background: "#b8f76a", color: "#0a0a0a", display: "flex", alignItems: "center", justifyContent: "center", fontSize: "18px", fontWeight: "600" }}>∞</span>
              <span style={{ fontSize: "18px", fontWeight: "600", letterSpacing: "-.02em" }}>avishkar</span>
            </div>
            <p style={{ fontSize: "14px", lineHeight: "1.6", color: "#a8a8a8" }}>The AI retention manager for medspas.</p>
            <p style={{ fontSize: "14px", color: "#a8a8a8" }}><a href="mailto:shriom.tyagi@avishkar.app" style={{ color: "inherit", textDecoration: "underline", textUnderlineOffset: "3px" }}>shriom.tyagi@avishkar.app</a></p>
          </div>
          <nav aria-label="Footer" style={{ display: "flex", flexWrap: "wrap", gap: "32px 72px" }}>
            <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
              <div style={{ fontSize: "13px", fontWeight: "600", marginBottom: "8px" }}>Product</div>
              <a href="#how" style={{ fontSize: "14px", color: "#a8a8a8", padding: "9px 0" }}>How it works</a>
              <a href="#product" style={{ fontSize: "14px", color: "#a8a8a8", padding: "9px 0" }}>Features</a>
              <a href="#pricing" style={{ fontSize: "14px", color: "#a8a8a8", padding: "9px 0" }}>Pricing</a>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
              <div style={{ fontSize: "13px", fontWeight: "600", marginBottom: "8px" }}>Company</div>
              <a href="#brand" style={{ fontSize: "14px", color: "#a8a8a8", padding: "9px 0" }}>Why Avishkar</a>
              <a href="#security" style={{ fontSize: "14px", color: "#a8a8a8", padding: "9px 0" }}>Security &amp; compliance</a>
              <Link href="/privacy" style={{ fontSize: "14px", color: "#a8a8a8", padding: "9px 0" }}>Privacy policy</Link>
              <Link href="/terms" style={{ fontSize: "14px", color: "#a8a8a8", padding: "9px 0" }}>Terms of service</Link>
            </div>
          </nav>
        </div>
        <div className="lp-wrap"><div className="lp-wm" aria-hidden="true"><span>avishkar</span></div></div>
        <div className="lp-wrap" style={{ marginTop: "28px", paddingTop: "24px", borderTop: "1px solid #1f1f1f", fontSize: "13px", color: "#8a8a86" }}>© 2026 Avishkar. All rights reserved.</div>
      </footer>

      </div>
    </>
  );
}
