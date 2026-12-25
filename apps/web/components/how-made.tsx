"use client";
// "How this message was made", on every patient card: the rule that matched, the details used, and what the AI did not see.
import { useT } from "@/lib/i18n";
import { conditions, DETAIL } from "@/components/templates";

export type Made = { edited?: boolean; segment_key?: string; source?: string; details?: Record<string, string>; names?: Record<string, string> };

export function HowMade({ made }: { made?: Made | null }) {
  const { t } = useT();
  if (!made) return null;
  return (
    <details className="made">
      <summary>{t("How this message was made")}</summary>
      {made.edited ? <ol><li>{t("Your team wrote or changed this text.")}</li><li>{t("No patient data was sent to an AI to make this message.")}</li></ol> : (
        <ol>
          <li>{t("This patient fits the message for:")} <strong>{conditions(t, made.segment_key ?? "universal", made.names) || t("Any patient")}</strong></li>
          <li>{made.source === "ai" ? t("The AI drafted the wording for that group in general. It knew nothing about this patient. Your clinic approved it.")
            : made.source === "starter" ? t("The wording is a starter message that your clinic approved.") : t("Your clinic wrote and approved the wording.")}</li>
          <li>{t("Our system put in these details from your records:")}
            <ul>{Object.entries(made.details ?? {}).map(([k, v]) => <li key={k}>{t(DETAIL[k] ?? k)}: <strong>{v}</strong></li>)}</ul></li>
          <li>{t("No patient data was sent to an AI to make this message.")}</li>
        </ol>
      )}
    </details>
  );
}
