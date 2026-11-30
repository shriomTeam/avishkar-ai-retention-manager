"use client";
import Link from "next/link";
import { useApi } from "@/lib/api";
import { ErrorState, Loading, SectionHead } from "@/components/ui";

/** The real numbers come from GET /sending-rules, which reads the same constants and settings the send code uses. */
type Rules = {
  clinic: string; timezone: string;
  quiet_hours: { start: number; end: number; off: boolean };
  weekly_limit: number; daily_new_actions: number; positive_daily_cap: number; cooldown_days: number; max_dormant_days: number;
  demo: { enabled: boolean; has_phone: boolean; has_email: boolean };
  auto_reply: boolean; auto_replies_per_day: number; sms_footer: string;
  email_ready: boolean; has_review_link: boolean; has_booking_link: boolean;
};

type Outcome = "blocked" | "held" | "redirected" | "added" | "safe";
const OUTCOME_LABEL: Record<Outcome, string> = {
  blocked: "Not sent", held: "Waits", redirected: "Redirected", added: "Added", safe: "Protected",
};

const hour = (h: number) => `${String(h).padStart(2, "0")}:00`;
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

function Status({ label, value, note, tone }: { label: string; value: string; note: string; tone: "ok" | "warn" | "neutral" }) {
  return (
    <div className={`how-status how-status--${tone}`}>
      <div className="how-status__label">{label}</div>
      <div className="how-status__value">{value}</div>
      <div className="how-status__note">{note}</div>
    </div>
  );
}

function Rule({ icon, title, children }: { icon: string; title: string; children: React.ReactNode }) {
  return (
    <li className="how-rule">
      <i className={`ti ${icon} how-rule__icon`} aria-hidden="true" />
      <div>
        <div className="how-rule__title">{title}</div>
        <div className="how-rule__text">{children}</div>
      </div>
    </li>
  );
}

function Stage({ n, title, when, children }: { n: number; title: string; when: string; children: React.ReactNode }) {
  return (
    <section className="how-stage" aria-labelledby={`stage-${n}`}>
      <div className="how-stage__num" aria-hidden="true">{n}</div>
      <div className="how-stage__body">
        <div className="how-stage__when">{when}</div>
        <h4 id={`stage-${n}`} className="how-stage__title">{title}</h4>
        {children}
      </div>
    </section>
  );
}

export default function HowSendingWorksPage() {
  const { data: r, error, reload } = useApi<Rules>("/sending-rules");
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!r) return <Loading rows={3} height={120} />;

  const hours = `${hour(r.quiet_hours.start)} to ${hour(r.quiet_hours.end)}`;
  const limit = plural(r.weekly_limit, "message");

  const finalChecks: { title: string; text: React.ReactNode; outcome: Outcome; why?: string }[] = [
    {
      title: "The patient still allows this channel",
      text: <>A text needs text-message consent and no STOP from the patient. An email needs email consent. This is checked again
        at the moment of sending, so a patient who opted out after the card was approved is still protected.</>,
      outcome: "blocked", why: "TCPA and carrier rules",
    },
    {
      title: "We have a way to reach them",
      text: <>A mobile number for a text, an email address for an email.</>,
      outcome: "blocked",
    },
    {
      title: "Your email footer is complete",
      text: <>Every marketing email must show your clinic&apos;s postal address. Until it is set in Connections, emails are not sent.
        {" "}{r.email_ready ? <strong>Yours is set.</strong> : <strong>Yours is missing. <Link href="/settings/connections">Add it in Connections</Link>.</strong>}</>,
      outcome: "blocked", why: "CAN-SPAM",
    },
    {
      title: `No more than ${limit} for each patient in 7 days`,
      text: <>Every text and email counts. Messages that failed to send do not count, and neither do answers to a patient&apos;s own
        text. This is a hard limit: the system holds to it even when staff approve. Owners can change it in{" "}
        <Link href="/settings">Settings</Link>.</>,
      outcome: "blocked",
    },
    {
      title: "Demo mode sends to your demo contacts only",
      text: <>While demo mode is on, every text and email goes to the demo phone or email instead of the patient, starting with
        “[Demo · patient name]”. If no demo contact is set, the message is stopped. It never falls back to the real patient.</>,
      outcome: "redirected",
    },
    {
      title: `Texts go out only between ${hours}`,
      text: <>In your clinic&apos;s time zone ({r.timezone}). A text approved at night waits and goes out by itself at{" "}
        {hour(r.quiet_hours.start)} the next morning. Emails are not held.</>,
      outcome: "held", why: "TCPA calling hours",
    },
    {
      title: "Never sent twice",
      text: <>Each approved message is recorded before it is handed to the phone or email provider. If anything is retried after a
        hiccup, the patient still gets it once.</>,
      outcome: "safe",
    },
    {
      title: "Opt-out text is added",
      text: <>Every text ends with “{r.sms_footer}”. Every email ends with your clinic name and postal address, and has an
        unsubscribe link. The AI never writes these: the system adds them, so they are never missing.</>,
      outcome: "added", why: "TCPA and CAN-SPAM",
    },
  ];

  return (
    <div className="how">
      <SectionHead title="How sending works" sub={<>
        Every message from {r.clinic} passes the checks on this page, every time. If one check fails, the message is not sent
        and the <Link href="/settings/audit">Audit log</Link> says why. Nothing here can be skipped by the AI.
      </>} />

      <h3 className="h3">Right now at {r.clinic}</h3>
      <div className="how-statuses">
        <Status label="Quiet hours" tone={r.quiet_hours.off ? "warn" : "ok"}
          value={r.quiet_hours.off ? "Off (test)" : hours}
          note={r.quiet_hours.off ? "Texts can go out at any hour. Turn this back on before real use." : `Texts only in this window, ${r.timezone}`} />
        <Status label="Weekly limit" tone="neutral" value={limit} note="For each patient, every 7 days" />
        <Status label="AI auto-reply" tone={r.auto_reply ? "warn" : "ok"} value={r.auto_reply ? "On" : "Off"}
          note={r.auto_reply ? `Simple replies go without approval, up to ${r.auto_replies_per_day} a day per patient` : "Staff approve every reply"} />
        <Status label="Demo mode" tone={r.demo.enabled ? "warn" : "neutral"} value={r.demo.enabled ? "On" : "Off"}
          note={r.demo.enabled ? "No patient is contacted. Messages go to your demo contacts." : "Messages go to patients"} />
        <Status label="Email" tone={r.email_ready ? "ok" : "warn"} value={r.email_ready ? "Ready" : "Needs address"}
          note={r.email_ready ? "Footer has your postal address" : "Emails stop until the postal address is set"} />
      </div>

      <h3 className="h3">The journey of a message</h3>
      <div className="how-stages">
        <Stage n={1} when="Every day, automatically" title="The system decides who needs a message">
          <ul className="how-rules">
            <Rule icon="ti-user-check" title="One open card per patient and reason">
              A patient never gets two open suggestions of the same kind at once.
            </Rule>
            <Rule icon="ti-calendar-off" title={`No repeats for ${r.cooldown_days} days`}>
              If we suggested a message of the same kind in the last {r.cooldown_days} days, we wait.
            </Rule>
            <Rule icon="ti-list-numbers" title={`At most ${r.daily_new_actions} new cards a day`}>
              Most urgent patients first, so your team is never flooded. Review requests and membership pitches have their own
              small limit of {r.positive_daily_cap} each.
            </Rule>
            <Rule icon="ti-snowflake" title={`Patients gone more than ${r.max_dormant_days} days are left alone`}>
              After a year without a visit, an automatic message is more likely to annoy than help.
            </Rule>
            <Rule icon="ti-star" title="Review requests only to loyal, happy patients">
              Three or more visits, no missed appointments, 2 to 10 days after a visit, and only when your review link is set
              ({r.has_review_link ? "it is" : <>it is not yet, <Link href="/settings">add it in Settings</Link></>}).
            </Rule>
          </ul>
        </Stage>

        <Stage n={2} when="Within minutes" title="The AI writes a draft">
          <ul className="how-rules">
            <Rule icon="ti-eye-off" title="It sees only what it needs">
              First name, treatment and visit history. Never the phone number, email, last name or date of birth.
            </Rule>
            <Rule icon="ti-ban" title="It never invents facts">
              No prices, discounts, dates, appointment times or provider names that are not in your records.
              {r.has_booking_link ? " It may include your booking link." : ""}
            </Rule>
            <Rule icon="ti-stethoscope" title="No medical claims">
              No promises of results and no mention of health conditions.
            </Rule>
            <Rule icon="ti-gift-off" title="No rewards for reviews">
              A review request never offers a discount or gift.
            </Rule>
            <Rule icon="ti-file-text" title="A safe template if the AI is down">
              Your team always gets a plain, safe draft to work with.
            </Rule>
          </ul>
        </Stage>

        <Stage n={3} when="When your team is ready" title="A person on your team approves it">
          <ul className="how-rules">
            <Rule icon="ti-hand-stop" title="Nothing goes out without a person">
              New outreach always waits for approval. The only exception is the AI auto-reply to a patient&apos;s own text, and
              only if an owner turned it on (see below).
            </Rule>
            <Rule icon="ti-lock" title="Only the channels the patient allowed">
              Text or email can only be picked when the patient agreed to it. The card says why an option is greyed out.
            </Rule>
            <Rule icon="ti-pencil" title="Edit before sending">
              Change any word. Every edit is recorded with who made it.
            </Rule>
            <Rule icon="ti-stack-2" title="Bulk send skips patients without consent">
              They stay on the list so nobody is missed by accident.
            </Rule>
          </ul>
        </Stage>

        <Stage n={4} when="The moment it is sent" title="Final checks, in this order">
          <ol className="how-checks">
            {finalChecks.map((c, i) => (
              <li key={c.title} className="how-check">
                <div className="how-check__num" aria-hidden="true">{i + 1}</div>
                <div className="how-check__body">
                  <div className="how-check__head">
                    <span className="how-check__title">{c.title}</span>
                    <span className={`how-tag how-tag--${c.outcome}`}>{OUTCOME_LABEL[c.outcome]}</span>
                  </div>
                  <div className="how-rule__text">{c.text}</div>
                  {c.why && <div className="how-check__why">Why: {c.why}</div>}
                </div>
              </li>
            ))}
          </ol>
          <div className="how-legend">
            <span><span className="how-tag how-tag--blocked">Not sent</span> stopped, shown in the Audit log</span>
            <span><span className="how-tag how-tag--held">Waits</span> sent later by itself</span>
            <span><span className="how-tag how-tag--redirected">Redirected</span> goes somewhere safe instead</span>
          </div>
        </Stage>

        <Stage n={5} when="After sending" title="We follow it to the patient's phone or inbox">
          <ul className="how-rules">
            <Rule icon="ti-checks" title="Delivery is tracked">
              The phone and email providers tell us when a message is delivered or bounced. Failures appear in the Audit log.
            </Rule>
          </ul>
        </Stage>
      </div>

      <h3 className="h3">When a patient texts back</h3>
      <div className="how-replies">
        <div className="how-reply">
          <div className="how-reply__when"><code>STOP</code> <code>UNSUBSCRIBE</code> <code>CANCEL</code> <code>END</code> <code>QUIT</code></div>
          <div className="how-reply__what">Opted out at once. No more texts until they send <code>START</code>.
            Handled by fixed rules, never by the AI.</div>
        </div>
        <div className="how-reply">
          <div className="how-reply__when"><code>HELP</code> <code>INFO</code></div>
          <div className="how-reply__what">An instant help message with your clinic name and how to opt out. Works even when the AI is off.</div>
        </div>
        <div className="how-reply">
          <div className="how-reply__when">“Thanks”, “OK”</div>
          <div className="how-reply__what">Saved, but not answered. This stops two automatic systems from texting each other forever.</div>
        </div>
        <div className="how-reply">
          <div className="how-reply__when">Wants to book, or asks a simple question</div>
          <div className="how-reply__what">The AI drafts a short answer.
            {r.has_booking_link ? " It may include your booking link." : " It asks for a day that suits them."} It never promises a time.
            {r.auto_reply
              ? ` Auto-reply is on, so it goes out without approval, up to ${r.auto_replies_per_day} a day per patient, and still passes every final check above.`
              : " Auto-reply is off, so a person approves it in Conversations."}</div>
        </div>
        <div className="how-reply how-reply--human">
          <div className="how-reply__when">Anything sensitive</div>
          <div className="how-reply__what">
            <strong>Always goes to a person, never answered by the AI alone:</strong> medical or safety questions (pain, swelling,
            allergy, pregnancy, side effects), money (price, refund, payment, insurance), cancelling or changing an appointment,
            complaints, anger or legal words. Also when the AI&apos;s draft mentions a price, or the AI cannot write a reply.
            It shows as <strong>Needs a person</strong> in <Link href="/conversations">Conversations</Link>.
          </div>
        </div>
        <div className="how-reply how-reply--human">
          <div className="how-reply__when">A complaint</div>
          <div className="how-reply__what">A <strong>Recovery</strong> card asks for a personal call from your team.</div>
        </div>
      </div>
      <p className="how-foot">Email works the same way: the unsubscribe link in every email, or marking it as spam, opts the patient out of email at once.</p>

      <h3 className="h3">Why a message was not sent</h3>
      <div className="card how-table-wrap">
        <table className="how-table">
          <thead><tr><th>The Audit log says</th><th>What it means</th><th>What to do</th></tr></thead>
          <tbody>
            {[
              ["not sent (no sms consent)", "The patient never agreed to texts, or replied STOP.", "Use email or a call. Only the patient can opt back in, by texting START."],
              ["not sent (no email consent)", "The patient did not agree to email, or unsubscribed.", "Use a text or a call."],
              ["not sent (no phone number) / (no email address)", "Your records have no number or address for them.", "Update the patient in your booking system. It syncs here."],
              ["not sent (email not configured)", "The email footer has no postal address yet.", <Link key="c" href="/settings/connections">Add it in Connections</Link>],
              ["not sent (frequency limit)", `The patient already got ${limit} in the last 7 days.`, "Nothing. The card can wait, or call the patient."],
              ["not sent (demo no phone) / (demo no email)", "Demo mode is on but has no demo contact for that channel.", <Link key="s" href="/settings">Add a demo contact in Settings</Link>],
              ["SMS held for quiet hours", `Approved outside ${hours}.`, `Nothing. It goes out at ${hour(r.quiet_hours.start)} by itself.`],
              ["send failed", "The phone or email provider refused it, for example a wrong number.", "Check the number or address, then try again."],
            ].map(([log, meaning, todo]) => (
              <tr key={log as string}>
                <td><code>{log}</code></td>
                <td>{meaning}</td>
                <td>{todo}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
