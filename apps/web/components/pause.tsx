"use client";
import { useState } from "react";
import { post } from "@/lib/api";
import { useToast } from "@/components/toast";
import { useT } from "@/lib/i18n";

/** Stop or start every message of the clinic. The page reloads so each screen shows the new state. */
export function PauseButton({ paused }: { paused: boolean }) {
  const { t } = useT();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const act = async () => {
    const question = paused ? t("Turn messages on again?")
      : t("Pause all messages? Approved messages that are not sent yet come back for review. Waiting campaign messages are cancelled.");
    if (!confirm(question)) return;
    setBusy(true);
    try { await post(paused ? "/sending/resume" : "/sending/pause"); window.location.reload(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); setBusy(false); }
  };
  return (
    <button type="button" className="conn__btn" disabled={busy} onClick={act}>
      {paused ? t("Turn messages on") : t("Pause all messages")}
    </button>
  );
}
