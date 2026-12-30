"use client";
import Link from "next/link";
import { useApi } from "@/lib/api";
import { useMe } from "@/components/me";
import { ErrorState, Loading, SectionHead } from "@/components/ui";
import { locale, T, useT } from "@/lib/i18n";
import { useRegion } from "@/lib/region";

/*
 * Every statement on this page was checked against the code and the Terraform setup (Dec 2026).
 * Keep it that way: when a protection changes, change this page in the same commit. Do not add a claim
 * that is not true today (for example backups or vendor BAAs) - put planned work under "What we are improving".
 */

type Settings = { hipaa_baa_signed_on: string | null };
type Member = { id: string; role: "owner" | "staff" };

function Point({ icon, title, children }: { icon: string; title: string; children: React.ReactNode }) {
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

function Area({ icon, title, lead, children }: { icon: string; title: string; lead: string; children: React.ReactNode }) {
  return (
    <section className="sec-area" aria-label={title}>
      <div className="sec-area__head">
        <span className="sec-area__icon" aria-hidden="true"><i className={`ti ${icon}`} /></span>
        <div>
          <h4 className="sec-area__title">{title}</h4>
          <div className="sec-area__lead">{lead}</div>
        </div>
      </div>
      <ul className="how-rules">{children}</ul>
    </section>
  );
}

const VENDORS: { name: string; role: string; data: string }[] = [
  { name: "Google Cloud", role: T("Hosting, database, background tasks, and the AI that helps write templates and read import files (Gemini on Vertex AI). US region (South Carolina)."),
    data: T("All data stored in Avishkar. The AI gets no patient data.") },
  { name: "Twilio", role: T("Sends and receives text messages."), data: T("The patient's mobile number and the text of each message.") },
  { name: "SendGrid (part of Twilio)", role: T("Sends emails."), data: T("The patient's email address and the text of each email.") },
  { name: "Your booking system", role: T("Where patient and visit data comes from. Avishkar only reads it."),
    data: T("Nothing is written back. Avishkar never books, changes or deletes anything there.") },
];

const EU_GOOGLE_ROLE = T("Hosting, database, background tasks, and the AI that helps write templates and read import files (Gemini on Vertex AI). EU regions (Paris; the task queue is in Belgium). Staff sign-in data may be processed outside the EU.");

const fmtDate = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString(locale(), { year: "numeric", month: "long", day: "numeric" });

export default function SecurityPage() {
  const { t, tn, tx } = useT();
  const me = useMe();
  const eu = useRegion() === "eu";
  const settings = useApi<Settings>("/settings");
  const team = useApi<Member[]>("/team");
  const auth = useApi<{ two_step: boolean }>("/auth/config");
  if (settings.error) return <ErrorState message={settings.error} onRetry={settings.reload} />;
  if (!settings.data || !me) return <Loading rows={3} height={120} />;

  const baa = settings.data.hipaa_baa_signed_on;
  const twoStep = auth.data?.two_step === true;
  const members = team.data ?? [];
  const owners = members.filter((m) => m.role === "owner").length;
  const clinic = me.tenant.name;

  return (
    <div className="how">
      <SectionHead title={t("Security & privacy")} sub={eu ? t("How {clinic}'s patient data is protected in Avishkar, in plain words. Avishkar is designed around the GDPR: limited access, only the data it needs, and a record of every action.", { clinic }) : t("How {clinic}'s patient data is protected in Avishkar, in plain words. Avishkar is built for HIPAA: it follows HIPAA's rules for who can see data, using only the data it needs, and keeping a record of every action.", { clinic })} />

      <div className="sec-note">
        <i className="ti ti-info-circle" aria-hidden="true" />
        <div>
          {eu ? tx("<b>Using software does not make a clinic GDPR compliant.</b> Compliance is shared: Avishkar protects the system, and your clinic decides who gets access and keeps its own devices safe. See <a>your part</a> below.",
            { b: (x) => <strong>{x}</strong>, a: (x) => <a href="#your-part">{x}</a> }) : tx("<b>No software is “HIPAA certified”.</b> There is no official HIPAA certificate for any product. Compliance is shared: Avishkar protects the system, and your clinic decides who gets access and keeps its own devices safe. See <a>your part</a> below.",
            { b: (x) => <strong>{x}</strong>, a: (x) => <a href="#your-part">{x}</a> })}
        </div>
      </div>

      <h3 className="h3">{t("At {clinic}", { clinic })}</h3>
      <div className="how-statuses">
        {eu ? (
          <div className="how-status how-status--neutral">
            <div className="how-status__label">{t("Data processing agreement")}</div>
            <div className="how-status__value">{t("Required")}</div>
            <div className="how-status__note">{t("Between your clinic and Avishkar. Ask your Avishkar contact.")}</div>
          </div>
        ) : (
        <div className={`how-status how-status--${baa ? "ok" : "warn"}`}>
          <div className="how-status__label">{t("Business Associate Agreement")}</div>
          <div className="how-status__value">{baa ? t("Signed") : t("Not recorded")}</div>
          <div className="how-status__note">
            {baa ? t("Signed with Avishkar on {date}", { date: fmtDate(baa) }) : tx("An owner can add the date in <link>Settings</link>", { link: (x) => <Link href="/settings">{x}</Link> })}
          </div>
        </div>
        )}
        <div className="how-status how-status--neutral">
          <div className="how-status__label">{t("People with access")}</div>
          <div className="how-status__value">{team.data ? members.length : "…"}</div>
          <div className="how-status__note">
            {team.data ? `${tn(owners, "{n} owner", "{n} owners")}, ${t("{n} staff", { n: members.length - owners })}. ` : ""}
            {tx("Only people added in <link>Team</link> can sign in", { link: (x) => <Link href="/settings/team">{x}</Link> })}
          </div>
        </div>
        <div className="how-status how-status--ok">
          <div className="how-status__label">{t("Audit log")}</div>
          <div className="how-status__value">{t("Cannot be edited")}</div>
          <div className="how-status__note">{t("Every action is recorded.")} <Link href="/settings/audit">{t("Open the Audit log")}</Link></div>
        </div>
        <div className="how-status how-status--ok">
          <div className="how-status__label">{t("Where data lives")}</div>
          <div className="how-status__value">{eu ? t("European Union") : t("United States")}</div>
          <div className="how-status__note">{eu ? t("Google Cloud, Paris region. Text and email providers process messages in the United States.") : t("Google Cloud, South Carolina region")}</div>
        </div>
      </div>

      <h3 className="h3">{t("How your data is protected")}</h3>
      <div className="sec-areas">
        <Area icon="ti-key" title={t("Who can get in")} lead={t("Only people your clinic invited, and only while they are on your team.")}>
          <Point icon="ti-brand-google" title={t("Sign in with Google only")}>
            {t("There are no Avishkar passwords to steal or reuse. Google checks the person, and the email must be verified.")}
          </Point>
          {twoStep && (
            <Point icon="ti-device-mobile" title={t("Two-step sign-in")}>
              {t("After Google, each person must enter a code from an authenticator app.")}
            </Point>
          )}
          <Point icon="ti-user-plus" title={t("Invite only")}>
            {t("Nobody can sign up. An owner must add each person first, in Team.")}
          </Point>
          <Point icon="ti-user-x" title={t("Removing someone works at once")}>
            {t("Every request checks that the person is still on your team, so a removed staff member loses access straight away.")}
          </Point>
          <Point icon="ti-shield-half" title={t("Access by role")}>
            {t("Each person is an owner, front desk, or has a role that an owner made with chosen permissions. Only owners can manage the team and roles.")}
          </Point>
          <Point icon="ti-clock" title={t("Sessions end by themselves")}>
            {t("A person who is inactive for 15 minutes is signed out, and a sign-in lasts at most 12 hours. Signing out ends the session on the server. The cookie cannot be read by page scripts.")}
          </Point>
          <Point icon="ti-building" title={t("Avishkar staff do not browse your patients")}>
            {t("Our team uses a separate admin sign-in. It shows clinic setup, patient counts, the names of services and staff, and how often you approve, change or swap a message, with the reason you give for a change. It shows your new text only if you choose to share it. We then take out the patient's name, email addresses, links and phone numbers where our system finds them. It does not show patient records.")}
          </Point>
        </Area>

        <Area icon="ti-layout-columns" title={t("Your data stays yours")} lead={t("Each clinic sees only its own patients, messages and settings.")}>
          <Point icon="ti-filter" title={t("Every request is limited to your clinic")}>
            {t("Each request is tied to the clinic of the person signed in. Automatic tests check that one clinic cannot see another clinic's patients, team or phone number.")}
          </Point>
          <Point icon="ti-lock-access" title={t("Changes must come from Avishkar itself")}>
            {t("Requests that change data are accepted only from the Avishkar web app, which blocks attacks from other websites.")}
          </Point>
        </Area>

        <Area icon="ti-filter-minus" title={t("Only the data we need")} lead={eu ? t("Data minimisation, built in.") : t("HIPAA's “minimum necessary” rule, built in.")}>
          <Point icon="ti-database" title={t("What we keep")}>
            {t("Name, phone, email, contact consent, and visit, treatment, package and purchase history from your booking system.")}
          </Point>
          <Point icon="ti-ban" title={t("What we never take")}>
            {t("No dates of birth, diagnoses, medical history, clinical notes, photos or payment card details.")}
          </Point>
          <Point icon="ti-sparkles" title={t("What the AI sees")}>
            {t("No patient data. It drafts reusable message templates for a category, such as skin care six months after a visit. It also reads the column names of a file you import and the names of your services. Patient names, contact details, visits and texts are never sent to it.")}
          </Point>
          <Point icon="ti-eye-off" title={t("System logs hide contact details")}>
            {t("Our application logs mask phone numbers and email addresses.")}
          </Point>
        </Area>

        <Area icon="ti-lock" title={t("Encryption and where data is kept")} lead={t("Encrypted on the way and while stored.")}>
          <Point icon="ti-lock-check" title={t("Encrypted on the way")}>
            {t("Every connection to Avishkar uses HTTPS. Our services reach the database only over encrypted connections.")}
          </Point>
          <Point icon="ti-database-off" title={t("The database is not on the internet")}>
            {t("It has no public internet address. Only Avishkar's own services can reach it, over a private network.")}
          </Point>
          <Point icon="ti-lock-square" title={t("Encrypted while stored")}>
            {t("Google Cloud encrypts all stored data. Your booking-system API key has a second layer of encryption on top.")}
          </Point>
          <Point icon="ti-key" title={t("Secrets are locked away")}>
            {t("Passwords and keys live in Google Secret Manager, never in code. Each part of the system can read only the secrets it needs.")}
          </Point>
        </Area>

        <Area icon="ti-file-text" title={t("A record of everything")} lead={t("So you can always answer “who did what, and when?”")}>
          <Point icon="ti-lock" title={t("The Audit log cannot be changed")}>
            {t("The database itself refuses to edit or delete an audit entry. Entries can only be added.")}
          </Point>
          <Point icon="ti-list-check" title={t("What it records")}>
            {t("Sign-ins, every approval, edit and skip with the person's name, every message sent, blocked or failed, patient replies and opt-outs, and every change to settings or your team.")}
          </Point>
          <Point icon="ti-download" title={t("Export any time")}>
            {tx("Download as CSV or PDF from the <link>Audit log</link>, for example for an audit.", { link: (x) => <Link href="/settings/audit">{x}</Link> })}
          </Point>
        </Area>

        <Area icon="ti-plug-connected" title={t("Connections to other systems")} lead={t("Nothing gets in without proof of who sent it.")}>
          <Point icon="ti-signature" title={t("Every incoming message is verified")}>
            {t("Patient texts, delivery receipts and email events are checked for a valid signature before anything is read, and unsigned calls are refused. Booking-system updates arrive at a secret address unique to your clinic, and are signature-checked too when your booking system provides a signing key.")}
          </Point>
          <Point icon="ti-eye" title={t("Read-only access to your booking system")}>
            {t("Avishkar reads appointments, clients and sales. It never books, changes or deletes anything there.")}
          </Point>
        </Area>

        <Area icon="ti-message-check" title={t("Protecting patients when we message them")} lead={t("Consent and patient rights come first.")}>
          <Point icon="ti-hand-stop" title={t("Consent checked at the moment of sending")}>
            {tx("STOP is handled by fixed rules, never by the AI, and works at once. Medical or sensitive replies always go to a person. All the rules are on <link>How sending works</link>.", { link: (x) => <Link href="/settings/sending">{x}</Link> })}
          </Point>
        </Area>
      </div>

      <h3 className="h3">{t("Companies we work with")}</h3>
      <div className="section-head__sub" style={{ marginBottom: 12 }}>
        {t("These services process data for Avishkar. Ask your Avishkar contact for the current agreements with each of them.")}
      </div>
      <div className="card how-table-wrap">
        <table className="how-table">
          <thead><tr><th>{t("Company")}</th><th>{t("What it does")}</th><th>{t("What data it gets")}</th></tr></thead>
          <tbody>
            {VENDORS.map((v) => (
              <tr key={v.name}><td><strong>{v.name === "Your booking system" ? t("Your booking system") : v.name}</strong></td><td>{t(eu && v.name === "Google Cloud" ? EU_GOOGLE_ROLE : v.role)}</td><td>{t(v.data)}</td></tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 className="h3" id="your-part">{t("Your part")}</h3>
      <div className="sec-part">
        <ul className="how-rules">
          <Point icon="ti-user-plus" title={t("Invite only who needs it")}>{t("Add people in Team only if their job needs patient data.")}</Point>
          <Point icon="ti-user-minus" title={t("Remove people the day they leave")}>{t("Their access ends at once.")}</Point>
          <Point icon="ti-device-mobile" title={t("Turn on 2-step sign-in in Google")}>{t("Ask every team member to use it on the Google account they sign in with.")}</Point>
          <Point icon="ti-logout" title={t("Sign out on shared computers")}>{t("Especially at the front desk.")}</Point>
          {eu ? <Point icon="ti-file-certificate" title={t("Sign the data processing agreement")}>{t("Sign it with Avishkar before patient data is used.")}</Point>
            : <Point icon="ti-file-certificate" title={t("Keep your BAA on record")}>{t("Sign the Business Associate Agreement with Avishkar and add the date in Settings.")}</Point>}
        </ul>
      </div>

      <h3 className="h3">{t("What we are improving")}</h3>
      <div className="sec-roadmap">
        {[
          T("A record of who opened each patient's details, not only who acted on them"),
          T("A second, database-level wall between clinics, on top of today's checks"),
          T("A written schedule for how long data is kept, and how it is deleted when a clinic leaves"),
        ].map((item) => (
          <div key={item} className="sec-roadmap__item"><i className="ti ti-progress" aria-hidden="true" /> {t(item)}</div>
        ))}
      </div>

      <p className="section-head__sub" style={{ marginTop: 24 }}>
        {tx("Our public pages: <p>Privacy policy</p> and <s>Terms of service</s>.", { p: (x) => <Link href="/privacy" target="_blank">{x}</Link>, s: (x) => <Link href="/terms" target="_blank">{x}</Link> })}
      </p>
    </div>
  );
}
