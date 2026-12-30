"use client";
// Asked when staff change a suggested message before sending it. The reason reaches Avishkar as feedback on the template.
// The new text does only when staff tick the box: it can hold things about the patient that no filter finds.
import { useId } from "react";
import { T, useT } from "@/lib/i18n";

export const WHY: Record<string, string> = {
  tone: T("It did not sound like us"), length: T("Too long or not clear"), wrong: T("A detail was wrong"),
  personal: T("I added something personal for this patient"), other: T("Another reason"),
};

export type Said = { why: string; share: boolean };
export const NOTHING_SAID: Said = { why: "", share: false };
/** What the approve request carries. A personal text is never shared, even when the box was ticked first. */
export const saidBody = (s: Said) => ({ why: s.why || null, share: s.share && s.why !== "personal" });

export function EditWhy({ value, onChange }: { value: Said; onChange: (v: Said) => void }) {
  const { t } = useT();
  const note = useId();
  const personal = value.why === "personal";
  return (
    <div className="why">
      <label>{t("Why did you change it? (optional)")}
        <select className="input" value={value.why} onChange={(e) => onChange({ why: e.target.value, share: value.share && e.target.value !== "personal" })}>
          <option value="">{t("Choose a reason")}</option>
          {Object.entries(WHY).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}
        </select>
      </label>
      {!personal && (
        <label className="why__share">
          <input type="checkbox" aria-describedby={note} checked={value.share} onChange={(e) => onChange({ ...value, share: e.target.checked })} />
          {t("Share my new text with Avishkar to improve the messages")}
        </label>
      )}
      <p id={note} aria-live="polite">{!personal && value.share
        ? t("We take out the patient's name, email addresses, links and phone numbers, but we can miss a misspelled name. Do not share a text that says anything else about the patient, such as their health.")
        : t("Avishkar sees that you changed it and the reason, not your text.")}</p>
    </div>
  );
}
