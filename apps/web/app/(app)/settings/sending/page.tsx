"use client";
import { useCan } from "@/components/me";
import { PauseButton } from "@/components/pause";
import Link from "next/link";
import { useApi } from "@/lib/api";
import { ErrorState, Loading, SectionHead } from "@/components/ui";
import { T, useT } from "@/lib/i18n";
import { useRegion } from "@/lib/region";

/** The real numbers come from GET /sending-rules, which reads the same constants and settings the send code uses. */
type Rules = {
  clinic: string; timezone: string;
  quiet_hours: { start: number; end: number; off: boolean };
  paused: boolean;
  weekly_limit: number; today_size: number; retry_days: number; positive_daily_cap: number; cooldown_days: number;
  demo: { enabled: boolean; has_phone: boolean; has_email: boolean };
  auto_reply: boolean; auto_reply_available: boolean; auto_replies_per_day: number; sms_footer: string;
  email_ready: boolean; whatsapp: boolean; has_review_link: boolean; has_booking_link: boolean;
};

type Outcome = "blocked" | "held" | "redirected" | "added" | "safe";
const OUTCOME_LABEL: Record<Outcome, string> = {
  blocked: T("Not sent"), held: T("Waits"), redirected: T("Redirected"), added: T("Added"), safe: T("Protected"),
};

const hour = (h: number) => `${String(h).padStart(2, "0")}:00`;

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
  const { t, tn, tx } = useT();
  const eu = useRegion() === "eu";
  const { data: r, error, reload } = useApi<Rules>("/sending-rules");
  const can = useCan();
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!r) return <Loading rows={3} height={120} />;

  const b = { b: (s: string) => <strong>{s}</strong> };
  const hours = t("{from} to {to}", { from: hour(r.quiet_hours.start), to: hour(r.quiet_hours.end) });
  const limit = tn(r.weekly_limit, "{n} message", "{n} messages");

  const finalChecks: { title: string; text: React.ReactNode; outcome: Outcome; why?: string }[] = [
    {
      title: t("The patient still allows this channel"),
      text: t("A text needs text-message consent and no STOP from the patient. An email needs email consent. This is checked again at the moment of sending, so a patient who opted out after the card was approved is still protected."),
      outcome: "blocked", why: eu ? t("GDPR and carrier rules") : t("TCPA and carrier rules"),
    },
    ...(r.whatsapp ? [{
      title: t("WhatsApp allows the message"),
      text: t("WhatsApp must have approved the exact words. The patient must have agreed to WhatsApp and not sent STOP there. In France, consent to texts does not count for WhatsApp. US numbers are left out. Your team can write freely only within 24 hours after the patient wrote."),
      outcome: "blocked" as const, why: t("WhatsApp rules"),
    }] : []),
    {
      title: t("We have a way to reach them"),
      text: t("A mobile number for a text, an email address for an email."),
      outcome: "blocked",
    },
    {
      title: t("Your email footer is complete"),
      text: <>{t("Every marketing email must show your clinic's postal address. Until it is set in Connections, emails are not sent.")}
        {" "}{r.email_ready ? <strong>{t("Yours is set.")}</strong> : <strong>{t("Yours is missing.")} {tx("<link>Add it in Connections</link>.", { link: (s) => <Link href="/settings/connections">{s}</Link> })}</strong>}</>,
      outcome: "blocked", why: eu ? t("French marketing law") : t("CAN-SPAM"),
    },
    {
      title: t("No more than {limit} for each patient in 7 days", { limit }),
      text: <>{t("Every text, email and WhatsApp message counts, but those sent together from one card or one campaign count as one. Messages that failed to send do not count, and neither do answers to a patient who wrote to you in the last 7 days. This is a hard limit: the system holds to it even when staff approve. Owners can change it in")}{" "}
        <Link href="/settings">{t("Settings")}</Link>.</>,
      outcome: "blocked",
    },
    {
      title: t("The patient still needs it"),
      text: t("Not sent when the patient booked a visit in the meantime, or when your clinic marked them as do not contact."),
      outcome: "blocked",
    },
    {
      title: t("The text is approved and complete"),
      text: t("It must come from an approved template or be typed by your team, with no detail missing and no prescription medicine named. If the template was withdrawn after you approved the card, the card comes back with another message."),
      outcome: "blocked",
    },
    {
      title: t("Demo mode sends to your demo contacts only"),
      text: t("While demo mode is on, every text and email goes to the demo phone or email instead of the patient, starting with “[Demo · patient name]”. If no demo contact is set, the message is stopped. It never falls back to the real patient."),
      outcome: "redirected",
    },
    {
      title: t("Texts go out only between {hours}", { hours }),
      text: eu ? t("In your clinic's time zone ({zone}). No texts at night, on Sundays or on French public holidays. An approved text waits and goes out by itself at {time} on the next allowed day. Emails are not held.", { zone: r.timezone, time: hour(r.quiet_hours.start) })
        : t("In your clinic's time zone ({zone}). A text approved at night waits and goes out by itself at {time} the next morning. Emails are not held.", { zone: r.timezone, time: hour(r.quiet_hours.start) }),
      outcome: "held", why: eu ? t("French SMS marketing rules") : t("TCPA calling hours"),
    },
    {
      title: t("Never sent twice"),
      text: t("Each approved message is recorded before it is handed to the phone or email provider. If anything is retried after a hiccup, the patient still gets it once."),
      outcome: "safe",
    },
    {
      title: t("Opt-out text is added"),
      text: t("Every text ends with “{footer}”. Every email ends with your clinic name and postal address, and has an unsubscribe link. The system adds these, so they are never missing.", { footer: r.sms_footer }),
      outcome: "added", why: eu ? t("GDPR and French marketing law") : t("TCPA and CAN-SPAM"),
    },
  ];

  return (
    <div className="how">
      <SectionHead title={t("How sending works")} sub={tx("Every message from {clinic} passes the checks on this page, every time. If one check fails, the message is not sent and the <link>Audit log</link> says why. Nothing here can be skipped.",
        { link: (s) => <Link href="/settings/audit">{s}</Link> }, { clinic: r.clinic })}
        actions={can(r.paused ? "settings.manage" : "messages.send") ? <PauseButton paused={r.paused} /> : null} />

      <h3 className="h3">{t("Right now at {clinic}", { clinic: r.clinic })}</h3>
      <div className="how-statuses">
        <Status label={t("Quiet hours")} tone={r.quiet_hours.off ? "warn" : "ok"}
          value={r.quiet_hours.off ? t("Off (test)") : hours}
          note={r.quiet_hours.off ? t("Texts can go out at any hour. Turn this back on before real use.") : t("Texts only in this window, {zone}", { zone: r.timezone })} />
        <Status label={t("Weekly limit")} tone="neutral" value={limit} note={t("For each patient, every 7 days")} />
        {r.auto_reply_available && <Status label={t("AI auto-reply")} tone={r.auto_reply ? "warn" : "ok"} value={r.auto_reply ? t("On") : t("Off")}
          note={r.auto_reply ? t("Simple replies go without approval, up to {n} a day per patient", { n: r.auto_replies_per_day }) : t("Staff approve every reply")} />}
        <Status label={t("Demo mode")} tone={r.demo.enabled ? "warn" : "neutral"} value={r.demo.enabled ? t("On") : t("Off")}
          note={r.demo.enabled ? t("No patient is contacted. Messages go to your demo contacts.") : t("Messages go to patients")} />
        <Status label={t("Email")} tone={r.email_ready ? "ok" : "warn"} value={r.email_ready ? t("Ready") : t("Needs address")}
          note={r.email_ready ? t("Footer has your postal address") : t("Emails stop until the postal address is set")} />
      </div>

      <h3 className="h3">{t("The journey of a message")}</h3>
      <div className="how-stages">
        <Stage n={1} when={t("Every day, automatically")} title={t("The system decides who needs a message")}>
          <ul className="how-rules">
            <Rule icon="ti-user-check" title={t("One open card per patient and reason")}>
              {t("A patient never gets two open suggestions of the same kind at once.")}
            </Rule>
            <Rule icon="ti-calendar-off" title={t("No repeats for {n} days", { n: r.cooldown_days })}>
              {t("If we suggested a review request or membership pitch of the same kind in the last {n} days, we wait.", { n: r.cooldown_days })}
            </Rule>
            <Rule icon="ti-list-numbers" title={t("Today holds {n} patients", { n: r.today_size })}>
              {t("Highest score first, so your team is never flooded. Patients nobody has contacted stay for tomorrow. Review requests and membership pitches keep a place in the list and have their own small limit of {n} each a day.", { n: r.positive_daily_cap })}
            </Rule>
            <Rule icon="ti-snowflake" title={t("A patient we contacted comes back after {n} days", { n: r.retry_days })}>
              {t("If they have not booked by then, they can be on Today again. Patients you skip stay off until you restore them.")}
            </Rule>
            <Rule icon="ti-star" title={t("Review requests only to loyal, happy patients")}>
              {t("Three or more visits, no missed appointments, 2 to 10 days after a visit, and only when your review link is set")}{" "}
              ({r.has_review_link ? t("it is") : <>{t("it is not yet,")} <Link href="/settings">{t("add it in Settings")}</Link></>}).
            </Rule>
          </ul>
        </Stage>

        <Stage n={2} when={t("Within minutes")} title={t("An approved message is chosen and filled in")}>
          <ul className="how-rules">
            <Rule icon="ti-eye-off" title={t("No AI sees your patients")}>
              {t("Messages come from templates that Avishkar has read and approved for your clinic. Our own system picks one and adds the first name and the other details. No patient data is sent to an AI.")}
            </Rule>
            <Rule icon="ti-ban" title={t("Nothing is made up")}>
              {t("No prices, discounts or dates. A template that needs a detail we do not have for this patient is not used.")}
              {r.has_booking_link ? ` ${t("Some messages include your booking link.")}` : ""}
            </Rule>
            <Rule icon="ti-stethoscope" title={t("No medical claims")}>
              {t("No promises of results, no health conditions and no names of prescription medicines.")}
            </Rule>
            <Rule icon="ti-repeat-off" title={t("Not the same message twice")}>
              {t("A patient does not get the same win-back message again within 18 months. Reminders for a regular treatment may repeat.")}
            </Rule>
            <Rule icon="ti-pencil" title={t("When no template fits")}>
              {t("The card says so. Your team writes the message or calls the patient.")}
            </Rule>
          </ul>
        </Stage>

        <Stage n={3} when={t("When your team is ready")} title={t("A person on your team approves it")}>
          <ul className="how-rules">
            <Rule icon="ti-hand-stop" title={t("Nothing goes out without a person")}>
              {r.auto_reply_available ? t("New outreach always waits for approval. The only exception is the AI auto-reply to a patient's own text, and only if an owner turned it on (see below).") : t("Every message waits for approval. There are no automatic replies.")}
            </Rule>
            <Rule icon="ti-lock" title={t("Only the channels the patient allowed")}>
              {t("Text or email can only be picked when the patient agreed to it. The card says why an option is greyed out.")}
            </Rule>
            <Rule icon="ti-pencil" title={t("Edit before sending")}>
              {t("Change any word. Every edit is recorded with who made it. A text that names a prescription medicine is refused.")}
            </Rule>
            <Rule icon="ti-stack-2" title={t("Bulk send skips patients without consent")}>
              {t("They stay on the list so nobody is missed by accident.")}
            </Rule>
          </ul>
        </Stage>

        <Stage n={4} when={t("The moment it is sent")} title={t("Final checks, in this order")}>
          <ol className="how-checks">
            {finalChecks.map((c, i) => (
              <li key={i} className="how-check">
                <div className="how-check__num" aria-hidden="true">{i + 1}</div>
                <div className="how-check__body">
                  <div className="how-check__head">
                    <span className="how-check__title">{c.title}</span>
                    <span className={`how-tag how-tag--${c.outcome}`}>{t(OUTCOME_LABEL[c.outcome])}</span>
                  </div>
                  <div className="how-rule__text">{c.text}</div>
                  {c.why && <div className="how-check__why">{t("Why: {why}", { why: c.why })}</div>}
                </div>
              </li>
            ))}
          </ol>
          <div className="how-legend">
            <span><span className="how-tag how-tag--blocked">{t("Not sent")}</span> {t("stopped, shown in the Audit log")}</span>
            <span><span className="how-tag how-tag--held">{t("Waits")}</span> {t("sent later by itself")}</span>
            <span><span className="how-tag how-tag--redirected">{t("Redirected")}</span> {t("goes somewhere safe instead")}</span>
          </div>
        </Stage>

        <Stage n={5} when={t("After sending")} title={t("We follow it to the patient's phone or inbox")}>
          <ul className="how-rules">
            <Rule icon="ti-checks" title={t("Delivery is tracked")}>
              {t("The phone and email providers tell us when a message is delivered or bounced. Failures appear in the Audit log.")}
            </Rule>
          </ul>
        </Stage>
      </div>

      <h3 className="h3">{t("When a patient texts back")}</h3>
      <div className="how-replies">
        <div className="how-reply">
          <div className="how-reply__when"><code>STOP</code> <code>UNSUBSCRIBE</code> <code>CANCEL</code> <code>END</code> <code>QUIT</code></div>
          <div className="how-reply__what">{tx("Opted out at once. No more texts until they send <code>START</code>. Handled by fixed rules.", { code: (s) => <code>{s}</code> })}</div>
        </div>
        <div className="how-reply">
          <div className="how-reply__when"><code>HELP</code> <code>INFO</code></div>
          <div className="how-reply__what">{t("An instant help message with your clinic name and how to opt out. It goes out by itself.")}</div>
        </div>
        <div className="how-reply">
          <div className="how-reply__when">{r.auto_reply_available ? t("“Thanks”, “OK”") : t("“Thanks”")}</div>
          <div className="how-reply__what">{t("Saved, but not answered. This stops two automatic systems from texting each other forever.")}</div>
        </div>
        <div className="how-reply">
          <div className="how-reply__when">{t("Wants to book, or asks a simple question")}</div>
          <div className="how-reply__what">{!r.auto_reply_available ? t("Goes to your team, who answer in Conversations. No AI reads it.") : <>{t("The AI drafts a short answer.")}
            {` ${r.has_booking_link ? t("It may include your booking link.") : t("It asks for a day that suits them.")} ${t("It never promises a time.")}`}
            {r.auto_reply
              ? ` ${t("Auto-reply is on, so it goes out without approval, up to {n} a day per patient, and still passes every final check above.", { n: r.auto_replies_per_day })}`
              : ` ${t("Auto-reply is off, so a person approves it in Conversations.")}`}</>}</div>
        </div>
        <div className="how-reply how-reply--human">
          <div className="how-reply__when">{t("Anything sensitive")}</div>
          <div className="how-reply__what">
            {!r.auto_reply_available ? tx("Goes to your team like every other text, marked <b>Needs a person</b> in <link>Conversations</link>.", { ...b, link: (s) => <Link href="/conversations">{s}</Link> }) : tx("<b>Always goes to a person, never answered by the AI alone:</b> medical or safety questions (pain, swelling, allergy, pregnancy, side effects), money (price, refund, payment, insurance), cancelling or changing an appointment, complaints, anger or legal words. Also when the AI's draft mentions a price, or the AI cannot write a reply. It shows as <b>Needs a person</b> in <link>Conversations</link>.",
              { ...b, link: (s) => <Link href="/conversations">{s}</Link> })}
          </div>
        </div>
        <div className="how-reply how-reply--human">
          <div className="how-reply__when">{t("A complaint")}</div>
          <div className="how-reply__what">{tx("A <b>Recovery</b> card asks for a personal call from your team.", b)}</div>
        </div>
      </div>
      <p className="how-foot">{t("Email works the same way: the unsubscribe link in every email, or marking it as spam, opts the patient out of email at once.")}</p>

      <h3 className="h3">{t("Why a message was not sent")}</h3>
      <div className="card how-table-wrap">
        <table className="how-table">
          <thead><tr><th>{t("The Audit log says")}</th><th>{t("What it means")}</th><th>{t("What to do")}</th></tr></thead>
          <tbody>
            {[
              ["not sent (no sms consent)", t("The patient never agreed to texts, or replied STOP."), t("Use email or a call. Only the patient can opt back in, by texting START.")],
              ["not sent (no email consent)", t("The patient did not agree to email, or unsubscribed."), t("Use a text or a call.")],
              ["not sent (no phone number) / (no email address)", t("Your records have no number or address for them."), t("Update the patient in your booking system. It syncs here.")],
              ["not sent (email not configured)", t("The email footer has no postal address yet."), <Link key="c" href="/settings/connections">{t("Add it in Connections")}</Link>],
              ["not sent (frequency limit)", t("The patient already got {limit} in the last 7 days.", { limit }), t("Nothing. The card can wait, or call the patient.")],
              ...(r.whatsapp ? [
                ["not sent (no whatsapp consent)", t("The patient never agreed to WhatsApp messages, or replied STOP there."), t("Ask the patient, then record it under Permission on the patient. They can also send START on WhatsApp.")],
                ["not sent (whatsapp us number)", t("WhatsApp does not deliver these messages to US numbers."), t("Use a text, an email or a call.")],
                ["not sent (whatsapp needs reconnect)", t("Meta no longer accepts the clinic's connection."), <Link key="w" href="/settings/connections">{t("Reconnect WhatsApp in Connections")}</Link>],
                ["not sent (whatsapp window closed)", t("More than 24 hours passed since the patient wrote on WhatsApp."), t("Answer with a text or a call.")],
              ] : []),
              ["not sent (already booked)", t("The patient booked a visit after the card was approved."), t("Nothing.")],
              ["not sent (do not contact)", t("Your clinic marked this patient as do not contact."), t("Nothing. An owner can lift the mark.")],
              ["not sent (no approved template)", t("The text did not come from an approved template or from your team."), t("Open the card and choose or write another message.")],
              ["not sent (demo no phone) / (demo no email)", t("Demo mode is on but has no demo contact for that channel."), <Link key="s" href="/settings">{t("Add a demo contact in Settings")}</Link>],
              ["SMS held for quiet hours", t("Approved outside {hours}.", { hours }), t("Nothing. It goes out at {time} by itself.", { time: hour(r.quiet_hours.start) })],
              ["not confirmed", t("The provider did not answer in time, so the message may have arrived. It is not sent again, to avoid a double message."), t("Ask the patient before you write again.")],
              ["send failed", t("The phone or email provider refused it, for example a wrong number."), t("Check the number or address, then try again.")],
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
