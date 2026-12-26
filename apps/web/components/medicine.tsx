"use client";
import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { Modal } from "@/components/ui";
import { useT } from "@/lib/i18n";

/** For a send that a person wrote. When the server answers 428 (the text names a prescription medicine), the person
 * is asked. "Send anyway" repeats the call with `confirm` set; "Cancel" ends it with a "Not sent" error. */
export function useMedicineGuard() {
  const { t, show } = useT();
  const [ask, setAsk] = useState<string | null>(null);
  const answer = useRef<(yes: boolean) => void>(() => {});

  // Escape closes only this question, not a window that is open under it.
  useEffect(() => {
    if (!ask) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { e.stopPropagation(); answer.current(false); } };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [ask]);

  async function guard<T>(send: (confirm: boolean) => Promise<T>): Promise<T> {
    try {
      return await send(false);
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 428) throw e;
      const yes = await new Promise<boolean>((resolve) => { answer.current = resolve; setAsk(e.message); });
      setAsk(null);
      if (!yes) throw new Error(t("Not sent."));
      return send(true);
    }
  }

  const dialog = ask && (
    <Modal title={t("Check before you send")} onClose={() => answer.current(false)}>
      <p>{show(ask)}</p>
      <p style={{ fontSize: 13 }}>{t("Some countries do not allow this in messages to patients. Your name is recorded if you send it.")}</p>
      <div className="modal__actions">
        <button type="button" className="conn__btn" onClick={() => answer.current(false)}>{t("Cancel")}</button>
        <button type="button" className="conn__btn" onClick={() => answer.current(true)}>{t("Send anyway")}</button>
      </div>
    </Modal>
  );
  return { guard, dialog };
}
