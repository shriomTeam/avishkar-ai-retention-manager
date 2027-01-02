"use client";
import { useEffect, useRef, useState } from "react";
import { post, useApi } from "@/lib/api";
import { type Channel, TREATMENT, useBase, useReasons } from "@/components/templates";
import { Loading, Modal } from "@/components/ui";
import { useT } from "@/lib/i18n";

type Plan = { kinds: string[]; criteria: number; missing: { criteria_id: string; channel: Channel }[]; left_today: number; ai_on: boolean };
const FAILS_IN_A_ROW = 3; // the AI is down: do not use up the day's requests

/** "Add starter messages": the fixed texts for everyone, or criteria by kind of treatment with AI drafts. */
export function StarterMenu({ primary, adding, onBasic, onTreatments }: { primary?: boolean; adding: boolean; onBasic: () => void; onTreatments: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  return (
    <div className="menu-wrap" ref={ref}>
      <button className={`conn__btn${primary ? " conn__btn--primary tpl__primary" : ""}`} disabled={adding} aria-haspopup="menu" aria-expanded={open}
        onClick={() => setOpen((o) => !o)}>{adding ? t("Adding…") : t("Add starter messages")} ▾</button>
      {open && (
        <div className="menu" role="menu" style={{ minWidth: 280 }}>
          <button role="menuitem" onClick={() => { setOpen(false); onBasic(); }}>{t("Basic messages")}
            <span className="crit__hint" style={{ display: "block" }}>{t("Ready-made texts for any patient. No AI.")}</span></button>
          <button role="menuitem" onClick={() => { setOpen(false); onTreatments(); }}>{t("Messages by treatment")}
            <span className="crit__hint" style={{ display: "block" }}>{t("Criteria for each kind of treatment, drafted by the AI.")}</span></button>
        </div>
      )}
    </div>
  );
}

/** Shows what will be made, then makes the criteria and asks for each draft the same way "Draft with AI" does. */
export function TreatmentsModal({ onClose, onDrafted }: { onClose: () => void; onDrafted: () => void }) {
  const { t, tn } = useT();
  const { failure } = useReasons();
  const base = useBase();
  const { data: plan, error: loadError } = useApi<Plan>(`${base}/treatments`);
  const [run, setRun] = useState<{ done: number; total: number; saved: number; failed: number; over: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stop = useRef(false);
  useEffect(() => () => { stop.current = true; }, []); // leaving the page asks for nothing more
  const busy = !!run && !run.over;

  const start = async () => {
    stop.current = false; setError(null);
    const now = { done: 0, total: 0, saved: 0, failed: 0, over: false };
    setRun({ ...now });
    try {
      const made = await post<Plan>(`${base}/treatments`);
      const todo = made.missing.slice(0, made.left_today);
      now.total = todo.length;
      setRun({ ...now });
      for (let i = 0, inARow = 0; i < todo.length && !stop.current; i++) {
        const job = await post<{ id: string }>(`${base}/criteria/${todo[i].criteria_id}/generate`, { channel: todo[i].channel, count: 1 });
        const result = await post<{ status: string; kept: number }>(`${base}/jobs/${job.id}/run`);
        now.done++; now.saved += result.kept; if (!result.kept) now.failed++;
        setRun({ ...now });
        inARow = result.status === "failed" ? inARow + 1 : 0;
        if (inARow >= FAILS_IN_A_ROW) { setError(t("The AI did not answer several times, so we stopped. Try again later.")); break; }
      }
    } catch (e) { setError(failure(e)); }
    setRun({ ...now, over: true });
    onDrafted();
  };
  const close = () => { stop.current = true; onClose(); };
  const today = plan ? Math.min(plan.missing.length, plan.left_today) : 0;

  return (
    <Modal title={t("Messages by treatment")} sub={t("For each reason you write and each kind of treatment your clinic's services fall into: one text and one email to approve.")} onClose={close}>
      {!plan ? loadError ? <div className="form-error" role="alert">{loadError}</div> : <Loading rows={2} height={32} /> : !plan.kinds.length ? (
        <p>{t("No kind of treatment is known for this clinic yet. Its services show here once it has imported its visits.")}</p>
      ) : (
        <>
          <p><strong>{plan.kinds.map((k) => t(TREATMENT[k] ?? k)).join(", ")}</strong></p>
          <p>{tn(plan.criteria, "{n} criteria", "{n} criteria")} · {tn(plan.missing.length, "{n} message to draft", "{n} messages to draft")}</p>
          {!plan.ai_on && <p className="form-error">{t("The AI is switched off right now. When it is on, it drafts from fixed choices, never from patient data.")}</p>}
          {plan.ai_on && plan.missing.length > plan.left_today && <p className="table__sub">{t("The AI can draft {n} more today. Start again tomorrow for the rest.", { n: plan.left_today })}</p>}
          <p className="table__sub">{t("The AI gets the kind of treatment and other fixed choices, and nothing about any patient or the clinic. You approve what it writes.")}</p>
        </>
      )}
      {run && (
        <p role="status" aria-live="polite">
          <strong>{t("{done} of {total} requests done", { done: run.done, total: run.total })}</strong> · {t("{saved} waiting for your approval", { saved: run.saved })}
          {run.failed > 0 && <> · {t("{failed} did not pass or got no answer", { failed: run.failed })}</>}
        </p>
      )}
      {error && <div className="form-error" role="alert">{error}</div>}
      <div className="modal__actions">
        <button className="conn__btn" onClick={close}>{busy ? t("Stop") : run ? t("Close") : t("Cancel")}</button>
        {!run?.over && <button className="conn__btn conn__btn--primary tpl__primary" disabled={busy || !plan?.ai_on || !today} onClick={start}>{busy ? t("Working…") : t("Start")}</button>}
      </div>
    </Modal>
  );
}
