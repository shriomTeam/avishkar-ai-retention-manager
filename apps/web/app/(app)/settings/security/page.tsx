"use client";
import Link from "next/link";
import { useApi } from "@/lib/api";
import { useMe } from "@/components/me";
import { ErrorState, Loading, SectionHead } from "@/components/ui";

/*
 * Every statement on this page was checked against the code and the Terraform setup (Nov 2026).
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
  { name: "Google Cloud", role: "Hosting, database, background tasks and the AI (Gemini on Vertex AI). US region (South Carolina).",
    data: "All data stored in Avishkar. The AI gets only first name and visit facts, and the text of a patient's reply." },
  { name: "Twilio", role: "Sends and receives text messages.", data: "The patient's mobile number and the text of each message." },
  { name: "SendGrid (part of Twilio)", role: "Sends emails.", data: "The patient's email address and the text of each email." },
  { name: "Your booking system", role: "Where patient and visit data comes from. Avishkar only reads it.",
    data: "Nothing is written back. Avishkar never books, changes or deletes anything there." },
];

const fmtDate = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" });

export default function SecurityPage() {
  const me = useMe();
  const settings = useApi<Settings>("/settings");
  const team = useApi<Member[]>("/team");
  if (settings.error) return <ErrorState message={settings.error} onRetry={settings.reload} />;
  if (!settings.data || !me) return <Loading rows={3} height={120} />;

  const baa = settings.data.hipaa_baa_signed_on;
  const members = team.data ?? [];
  const owners = members.filter((m) => m.role === "owner").length;
  const clinic = me.tenant.name;

  return (
    <div className="how">
      <SectionHead title="Security & privacy" sub={<>
        How {clinic}&apos;s patient data is protected in Avishkar, in plain words. Avishkar is built for HIPAA: it follows
        HIPAA&apos;s rules for who can see data, using only the data it needs, and keeping a record of every action.
      </>} />

      <div className="sec-note">
        <i className="ti ti-info-circle" aria-hidden="true" />
        <div>
          <strong>No software is “HIPAA certified”.</strong> There is no official HIPAA certificate for any product. Compliance
          is shared: Avishkar protects the system, and your clinic decides who gets access and keeps its own devices safe.
          See <a href="#your-part">your part</a> below.
        </div>
      </div>

      <h3 className="h3">At {clinic}</h3>
      <div className="how-statuses">
        <div className={`how-status how-status--${baa ? "ok" : "warn"}`}>
          <div className="how-status__label">Business Associate Agreement</div>
          <div className="how-status__value">{baa ? "Signed" : "Not recorded"}</div>
          <div className="how-status__note">
            {baa ? `Signed with Avishkar on ${fmtDate(baa)}` : <>An owner can add the date in <Link href="/settings">Settings</Link></>}
          </div>
        </div>
        <div className="how-status how-status--neutral">
          <div className="how-status__label">People with access</div>
          <div className="how-status__value">{team.data ? members.length : "…"}</div>
          <div className="how-status__note">
            {team.data ? `${owners} owner${owners === 1 ? "" : "s"}, ${members.length - owners} staff. ` : ""}
            Only people added in <Link href="/settings/team">Team</Link> can sign in
          </div>
        </div>
        <div className="how-status how-status--ok">
          <div className="how-status__label">Audit log</div>
          <div className="how-status__value">Cannot be edited</div>
          <div className="how-status__note">Every action is recorded. <Link href="/settings/audit">Open the Audit log</Link></div>
        </div>
        <div className="how-status how-status--ok">
          <div className="how-status__label">Where data lives</div>
          <div className="how-status__value">United States</div>
          <div className="how-status__note">Google Cloud, South Carolina region</div>
        </div>
      </div>

      <h3 className="h3">How your data is protected</h3>
      <div className="sec-areas">
        <Area icon="ti-key" title="Who can get in" lead="Only people your clinic invited, and only while they are on your team.">
          <Point icon="ti-brand-google" title="Sign in with Google only">
            There are no Avishkar passwords to steal or reuse. Google checks the person, and the email must be verified.
          </Point>
          <Point icon="ti-user-plus" title="Invite only">
            Nobody can sign up. An owner must add each person first, in Team.
          </Point>
          <Point icon="ti-user-x" title="Removing someone works at once">
            Every request checks that the person is still on your team, so a removed staff member loses access straight away.
          </Point>
          <Point icon="ti-shield-half" title="Owners and staff">
            Only owners can change settings, connections, team members and how messages are sent.
          </Point>
          <Point icon="ti-clock" title="Sessions end by themselves">
            A sign-in lasts at most 12 hours. The session is kept in a protected cookie that page scripts cannot read.
          </Point>
          <Point icon="ti-building" title="Avishkar staff do not browse your patients">
            Our team uses a separate admin sign-in. It shows clinic setup and patient counts, not patient records.
          </Point>
        </Area>

        <Area icon="ti-layout-columns" title="Your data stays yours" lead="Each clinic sees only its own patients, messages and settings.">
          <Point icon="ti-filter" title="Every request is limited to your clinic">
            Each request is tied to the clinic of the person signed in. Automatic tests check that one clinic cannot see
            another clinic&apos;s patients, team or phone number.
          </Point>
          <Point icon="ti-lock-access" title="Changes must come from Avishkar itself">
            Requests that change data are accepted only from the Avishkar web app, which blocks attacks from other websites.
          </Point>
        </Area>

        <Area icon="ti-filter-minus" title="Only the data we need" lead="HIPAA's “minimum necessary” rule, built in.">
          <Point icon="ti-database" title="What we keep">
            Name, phone, email, contact consent, and visit, treatment, package and purchase history from your booking system.
          </Point>
          <Point icon="ti-ban" title="What we never take">
            No dates of birth, diagnoses, medical history, clinical notes, photos or payment card details.
          </Point>
          <Point icon="ti-sparkles" title="What the AI sees">
            Only the first name and visit facts (treatment, number of visits, days since the last one). Never the phone
            number, email, last name or date of birth. When a patient texts back, the AI also reads that reply.
          </Point>
          <Point icon="ti-eye-off" title="System logs hide contact details">
            Our application logs mask phone numbers and email addresses.
          </Point>
        </Area>

        <Area icon="ti-lock" title="Encryption and where data is kept" lead="Encrypted on the way and while stored.">
          <Point icon="ti-lock-check" title="Encrypted on the way">
            Every connection to Avishkar uses HTTPS. Our services reach the database only over encrypted connections.
          </Point>
          <Point icon="ti-database-off" title="The database is not on the internet">
            It has no public internet address. Only Avishkar&apos;s own services can reach it, over a private network.
          </Point>
          <Point icon="ti-lock-square" title="Encrypted while stored">
            Google Cloud encrypts all stored data. Your booking-system API key has a second layer of encryption on top.
          </Point>
          <Point icon="ti-key" title="Secrets are locked away">
            Passwords and keys live in Google Secret Manager, never in code. Each part of the system can read only the
            secrets it needs.
          </Point>
        </Area>

        <Area icon="ti-file-text" title="A record of everything" lead="So you can always answer “who did what, and when?”">
          <Point icon="ti-lock" title="The Audit log cannot be changed">
            The database itself refuses to edit or delete an audit entry. Entries can only be added.
          </Point>
          <Point icon="ti-list-check" title="What it records">
            Sign-ins, every approval, edit and skip with the person&apos;s name, every message sent, blocked or failed,
            patient replies and opt-outs, and every change to settings or your team.
          </Point>
          <Point icon="ti-download" title="Export any time">
            Download as CSV or PDF from the <Link href="/settings/audit">Audit log</Link>, for example for an audit.
          </Point>
        </Area>

        <Area icon="ti-plug-connected" title="Connections to other systems" lead="Nothing gets in without proof of who sent it.">
          <Point icon="ti-signature" title="Every incoming message is verified">
            Patient texts, delivery receipts and email events are checked for a valid signature before anything is read,
            and unsigned calls are refused. Booking-system updates arrive at a secret address unique to your clinic, and
            are signature-checked too when your booking system provides a signing key.
          </Point>
          <Point icon="ti-eye" title="Read-only access to your booking system">
            Avishkar reads appointments, clients and sales. It never books, changes or deletes anything there.
          </Point>
        </Area>

        <Area icon="ti-message-check" title="Protecting patients when we message them" lead="Consent and patient rights come first.">
          <Point icon="ti-hand-stop" title="Consent checked at the moment of sending">
            STOP is handled by fixed rules, never by the AI, and works at once. Medical or sensitive replies always go to a
            person. All the rules are on <Link href="/settings/sending">How sending works</Link>.
          </Point>
        </Area>
      </div>

      <h3 className="h3">Companies we work with</h3>
      <div className="section-head__sub" style={{ marginBottom: 12 }}>
        These services process data for Avishkar. Ask your Avishkar contact for the current agreements with each of them.
      </div>
      <div className="card how-table-wrap">
        <table className="how-table">
          <thead><tr><th>Company</th><th>What it does</th><th>What data it gets</th></tr></thead>
          <tbody>
            {VENDORS.map((v) => (
              <tr key={v.name}><td><strong>{v.name}</strong></td><td>{v.role}</td><td>{v.data}</td></tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 className="h3" id="your-part">Your part</h3>
      <div className="sec-part">
        <ul className="how-rules">
          <Point icon="ti-user-plus" title="Invite only who needs it">Add people in Team only if their job needs patient data.</Point>
          <Point icon="ti-user-minus" title="Remove people the day they leave">Their access ends at once.</Point>
          <Point icon="ti-device-mobile" title="Turn on 2-step sign-in in Google">Ask every team member to use it on the Google account they sign in with.</Point>
          <Point icon="ti-logout" title="Sign out on shared computers">Especially at the front desk.</Point>
          <Point icon="ti-file-certificate" title="Keep your BAA on record">Sign the Business Associate Agreement with Avishkar and add the date in Settings.</Point>
        </ul>
      </div>

      <h3 className="h3">What we are improving</h3>
      <div className="sec-roadmap">
        {[
          "A record of who opened each patient's details, not only who acted on them",
          "Automatic sign-out after a period of no activity, and sign-out that ends the session everywhere",
          "An option for owners to require 2-step sign-in for the whole team",
          "A second, database-level wall between clinics, on top of today's checks",
          "A written schedule for how long data is kept, and how it is deleted when a clinic leaves",
        ].map((t) => (
          <div key={t} className="sec-roadmap__item"><i className="ti ti-progress" aria-hidden="true" /> {t}</div>
        ))}
      </div>

      <p className="section-head__sub" style={{ marginTop: 24 }}>
        Our public pages: <Link href="/privacy" target="_blank">Privacy policy</Link> and <Link href="/terms" target="_blank">Terms of service</Link>.
      </p>
    </div>
  );
}
