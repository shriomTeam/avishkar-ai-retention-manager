"use client";
// Asked when staff change a suggested message before sending it. The answers reach Avishkar as feedback on the template.
import { T, useT } from "@/lib/i18n";

export const WHY: Record<string, string> = {
  tone: T("It did not sound like us"), length: T("Too long or not clear"), wrong: T("A detail was wrong"),
  personal: T("I added something personal for this patient"), other: T("Another reason"),
};

export function EditWhy({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { t } = useT();
  return (
    <div className="why">
      <label>{t("Why did you change it? (optional)")}
        <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{t("Choose a reason")}</option>
          {Object.entries(WHY).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}
        </select>
      </label>
      <p>{value === "personal" ? t("Avishkar only sees that you changed it, not your text.")
        : t("Avishkar sees your new wording to improve the messages, with the patient's name and contact details taken out.")}</p>
    </div>
  );
}
