"use client";
// "How this message was made", on every patient card: the rule that matched, the details used, and what the AI did not see.
import { useT } from "@/lib/i18n";
import { conditions, DETAIL } from "@/components/templates";

export type Made = { edited?: boolean; standard?: boolean; segment_key?: string; source?: string; approved_by?: string; details?: Record<string, string>; names?: Record<string, string> };

export function HowMade({ made, call = false }: { made?: Made | null; call?: boolean }) {
  const { t } = useT();
  if (!made) return null;
  return (
    <details className="made">
      <summary>{call ? t("How this script was made") : t("How this message was made")}</summary>
      {made.standard ? <ol><li>{t("This is our standard call script. It is used until a call script is approved for your clinic.")}</li><li>{t("Our system put in the patient's details from your records. No patient data was sent to an AI.")}</li></ol>
        : made.edited ? <ol><li>{t("Your team wrote or changed this text.")}</li><li>{t("No patient data was sent to an AI to make this message.")}</li></ol> : (
        <ol>
          <li>{t("This patient fits the message for:")} <strong>{conditions(t, made.segment_key ?? "universal", made.names) || t("Any patient")}</strong></li>
          <li>{made.source === "ai" ? t("The AI drafted the wording for that group in general. It knew nothing about this patient.")
            : made.source === "ai_changed" ? t("The AI drafted the wording for that group in general, and a person changed it. The AI knew nothing about this patient.")
            : made.source === "starter" ? t("The wording is a standard message.") : t("The wording was written by hand.")}{" "}
            {made.approved_by === "avishkar" ? t("Avishkar approved it.") : made.approved_by === "clinic" ? t("Your clinic approved it.") : t("It was approved before use.")}</li>
          <li>{t("Our system put in these details from your records:")}
            <ul>{Object.entries(made.details ?? {}).map(([k, v]) => <li key={k}>{t(DETAIL[k] ?? k)}: <strong>{v}</strong></li>)}</ul></li>
          <li>{t("No patient data was sent to an AI to make this message.")}</li>
        </ol>
      )}
    </details>
  );
}
