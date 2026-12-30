import type { Metadata } from "next";
import { LegalPage, Section, SUPPORT_EMAIL } from "@/components/legal";

export const metadata: Metadata = { title: "Privacy policy" };

// The EU wording is a draft: a lawyer must approve it before real French patient data is used.
export default function PrivacyPage() {
  const eu = process.env.REGION === "eu";
  return (
    <LegalPage
      title="Privacy policy"
      intro="This page explains what data Avishkar handles, why, who else touches it, and how we protect it. Avishkar is a service for medspas and clinics. The clinic decides what to do with its patients' data. Avishkar processes it on the clinic's behalf.">
      <Section id="roles" title="Who is responsible for what">
        <p>For patient data, the clinic is the business that decides how the data is used. Avishkar acts as its service provider. {eu ? "Under the GDPR the clinic is the controller and Avishkar is its processor. We sign a data processing agreement before patient data is used." : "For clinics that are covered by HIPAA, we sign a Business Associate Agreement before patient data is used."}</p>
        <p>For the sign-in details of clinic staff, and for visitors to this website, Avishkar is responsible for the data.</p>
      </Section>

      <Section id="collect" title="What we collect">
        <p><strong>Clinic staff.</strong> Your name and email address from your Google account when you sign in. We record the actions you take in the app (for example approving or skipping a message) in an audit log.</p>
        <p><strong>Patients.</strong> The clinic connects its booking system. From it we read:</p>
        <ul>
          <li>name, mobile number and email address, and gender when the clinic&apos;s file has it;</li>
          <li>whether the patient agreed to be contacted;</li>
          <li>visit, treatment, package and purchase history.</li>
        </ul>
        <p>We also keep the messages we send for the clinic and the replies patients send back.</p>
        <p><strong>What we do not collect.</strong> No dates of birth, diagnoses, medical history, clinical notes, photos or payment card details.</p>
        <p><strong>This website.</strong> The landing page does not use advertising or tracking cookies.</p>
      </Section>

      <Section id="use" title="How we use data">
        <ul>
          <li>To work out which patients need a follow-up, and to draft messages for the clinic team to approve.</li>
          <li>To send texts and emails that the clinic approved, and to handle replies and opt-outs.</li>
          <li>To show the clinic its reports and to keep the audit log.</li>
          <li>To keep the service secure and to fix faults.</li>
        </ul>
        <p>We do not sell personal data. We do not use patient data to advertise.</p>
      </Section>

      <Section id="ai" title="How the AI uses data">
        <p>Avishkar uses an AI model (Gemini on Google Cloud Vertex AI), and does not send it patient data. The AI helps us write reusable message templates for a category, for example skin care six months after a visit. It also reads the column names of a file that a clinic imports, and the names of the clinic&apos;s services. It does not receive patient names, contact details, visits, notes or text messages.</p>
        <p>A person reads and approves every template before it is used: Avishkar, or the clinic itself for templates it approved before Avishkar took over this step. Every clinic has its own templates. Our own software chooses a template for a patient and fills in the details, and clinic staff approve or change each message before it is sent. Avishkar sees how often each template is sent, approved as written, changed or swapped for another, and the reason staff give for a change. Avishkar sees the new wording only if staff choose to share it to improve the template. Our software then takes out the patient&apos;s name, email addresses, links and phone numbers where it finds them, and staff are asked not to share a text that says anything else about the patient. A text that staff mark as personal is never shared. This wording is not sent to the AI. Clinic staff answer patients&apos; replies. The words STOP and similar opt-out words are handled by fixed rules.</p>
      </Section>

      <Section id="share" title="Who else processes data">
        <ul>
          <li><strong>Google Cloud</strong> hosts the service, database, background tasks and the AI. {eu ? "Data is stored in the European Union. Staff sign-in data may be processed outside it." : "Data is stored in the United States."}</li>
          <li><strong>Twilio</strong> sends and receives text messages, and <strong>SendGrid</strong> (part of Twilio) sends emails.{eu && " They process message data in the United States."}</li>
          <li><strong>The clinic&apos;s booking system</strong> is where the data comes from. Avishkar only reads from it.</li>
        </ul>
        <p>We share data with these companies only so they can provide the service. We may also share data when the law requires it.</p>
      </Section>

      <Section id="security" title="How we protect data">
        <ul>
          <li>Sign-in is by Google only, and only people the clinic invited can enter.</li>
          <li>Each clinic sees only its own data.</li>
          <li>All connections use HTTPS. The database is not reachable from the internet. Stored data is encrypted.</li>
          <li>The audit log cannot be edited or deleted.</li>
          <li>Application logs hide phone numbers and email addresses.</li>
        </ul>
        <p>Clinic owners can see a plain-language description of these protections in the app under Settings, Security &amp; privacy. No system is perfectly secure, and we cannot promise that nothing will ever go wrong.</p>
      </Section>

      <Section id="cookies" title="Cookies">
        <p>The app uses one cookie to keep you signed in. It is needed for the service to work, it cannot be read by page scripts, and it ends after at most 12 hours.</p>
      </Section>

      <Section id="keep" title="How long we keep data">
        <p>We keep clinic and patient data while the clinic uses Avishkar. A written schedule for how long data is kept, and how it is deleted when a clinic leaves, is still being prepared. Until then, a clinic can ask us to delete its data at any time by writing to the email below. Audit log entries are kept as records and are not edited.</p>
      </Section>

      <Section id="rights" title="Your choices and rights">
        <p><strong>Patients.</strong> You can stop text messages at any time by replying STOP, and you can unsubscribe from any email. To see, correct or delete your data, contact the clinic that holds your record. The clinic can ask us to help, and we will act on its instructions. You can also write to us and we will pass your request to the clinic.</p>
        <p><strong>Clinic staff.</strong> You can ask us what data we hold about your sign-in and ask us to correct it.</p>
        <p>{eu ? "Under the GDPR you can ask to see, correct, delete or receive your data, and object to its use. You can also complain to your data protection authority, in France the CNIL." : "Depending on where you live, you may have more rights under local law. Write to us and we will tell you what we can do."}</p>
      </Section>

      <Section id="children" title="Children">
        <p>Avishkar is for clinics and their staff. It is not meant for children, and we do not knowingly collect data from them for our own purposes.</p>
      </Section>

      <Section id="changes" title="Changes to this policy">
        <p>If we change this policy, we will update the date at the top of this page. For big changes, we will also tell clinics by email.</p>
      </Section>

      <Section id="contact" title="Contact">
        <p>Email <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a> for any privacy question or request.</p>
      </Section>
    </LegalPage>
  );
}
