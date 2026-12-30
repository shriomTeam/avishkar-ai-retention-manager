import type { Metadata } from "next";
import Link from "next/link";
import { LegalPage, Section, SUPPORT_EMAIL } from "@/components/legal";

export const metadata: Metadata = { title: "Terms of service" };

// The EU wording is a draft: a lawyer must approve it before real French patient data is used.
export default function TermsPage() {
  const eu = process.env.REGION === "eu";
  return (
    <LegalPage
      title="Terms of service"
      intro="These terms apply when your clinic uses Avishkar. By signing in or using the service, you agree to them on behalf of your clinic. If your clinic has signed a separate written agreement with Avishkar, that agreement comes first where the two differ.">
      <Section id="service" title="The service">
        <p>Avishkar reads patient and visit data from your booking system, finds patients who may need a follow-up, and drafts texts and emails for your team to approve. You can also use it to see reports, review conversations and export an audit log.</p>
      </Section>

      <Section id="accounts" title="Accounts and access">
        <ul>
          <li>People sign in with Google, and only after a clinic owner has added them.</li>
          <li>Owners are responsible for who is on the team. Remove people the day they leave.</li>
          <li>Keep your Google account secure. You are responsible for what is done with your sign-in.</li>
        </ul>
      </Section>

      <Section id="clinic" title="Your responsibilities">
        <ul>
          <li>You have the right to use the patient data you connect, and the data is accurate to the best of your knowledge.</li>
          <li>You have the consent that the law requires before you text or email a patient, including under {eu ? "the GDPR and French marketing law" : "the TCPA and CAN-SPAM"}. Avishkar checks the consent your booking system provides, but you remain responsible.</li>
          <li>You read every message before you approve it, and you treat the suggested texts as drafts, not as final advice.</li>
          <li>You follow the laws that apply to your clinic, including {eu ? "data protection and health-data law" : "HIPAA where it applies"}.</li>
        </ul>
      </Section>

      <Section id="ai" title="Message templates">
        <p>Suggested messages come from templates, some of them drafted with an AI model. A person approves every template before it is used: Avishkar, or your own clinic for templates it approved before Avishkar took over this step. They can still contain mistakes. Avishkar does not give medical advice and is not a substitute for a clinician. Patients&apos; replies are sent to your team, and your team decides what to do. You are responsible for any message sent from your account.</p>
      </Section>

      <Section id="use" title="Acceptable use">
        <p>Do not use Avishkar to send spam, to message people who have opted out, to send unlawful or misleading messages, to attack or probe the service, or to access another clinic&apos;s data. We may block a message or suspend access if we think a rule is being broken.</p>
      </Section>

      <Section id="data" title="Your data">
        <p>Your clinic keeps all rights in its data. You allow Avishkar to process it only to provide the service, as described in our <Link href="/privacy">Privacy policy</Link>. {eu ? "A data processing agreement covers this processing." : "For clinics covered by HIPAA, a Business Associate Agreement covers this processing."}</p>
      </Section>

      <Section id="fees" title="Fees">
        <p>Pricing is coming soon. Until it is published, fees are agreed with you in writing before they apply.</p>
      </Section>

      <Section id="availability" title="Availability and changes">
        <p>We work to keep Avishkar running, but we do not promise that it will always be available or free of faults. Texts and emails depend on outside providers and may be delayed or fail. We may change or end features, and we will try to tell you first about changes that matter.</p>
      </Section>

      <Section id="ip" title="Ownership">
        <p>Avishkar and its software, design and content belong to Avishkar. We give your clinic a limited right to use the service while the agreement lasts. You may not copy it, resell it or try to take it apart.</p>
      </Section>

      <Section id="end" title="Ending the agreement">
        <p>You can stop using Avishkar at any time. We may suspend or end access if these terms are broken or if the law requires it. When a clinic leaves, it can ask us to delete its data. Write to the email below.</p>
      </Section>

      <Section id="liability" title="Disclaimers and limits">
        <p>Avishkar is provided as it is. To the extent the law allows, we are not responsible for indirect or lost profits, and our total responsibility for any claim is limited to the fees your clinic paid in the 12 months before the claim. Nothing here limits responsibility that the law does not allow to be limited.</p>
      </Section>

      <Section id="law" title="Changes and governing law">
        <p>We may update these terms and will change the date at the top of this page. If you keep using Avishkar after a change, you accept the new terms. The agreement you sign with Avishkar sets the governing law and where disputes are heard.</p>
      </Section>

      <Section id="contact" title="Contact">
        <p>Email <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a> with any question about these terms.</p>
      </Section>
    </LegalPage>
  );
}
