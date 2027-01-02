"use client";
import { useEffect, useRef, useState } from "react";
import { post, useApi } from "@/lib/api";
import { TREATMENT, useBase, useReasons } from "@/components/templates";
import { Loading, Modal } from "@/components/ui";
import { useT } from "@/lib/i18n";

type Plan = { kinds: string[]; criteria: number; groups: { key: string; missing: unknown[] }[]; left_today: number; ai_on: boolean };
const toDraft = (plan: Plan) => plan.groups.filter((g) => g.missing.length);
const messages = (groups: Plan["groups"]) => groups.reduce((n, g) => n + g.missing.length, 0);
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

/** Shows what will be made, then makes the criteria and asks the AI once for each group of treatments. */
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
      const todo = toDraft(made).slice(0, made.left_today);
      now.total = messages(todo);
      setRun({ ...now });
      for (let i = 0, inARow = 0; i < todo.length && !stop.current; i++) {
        const asked = await post<{ id: string }>(`${base}/treatments/requests`, { group: todo[i].key });
        const result = await post<{ status: string; kept: number }>(`${base}/treatments/requests/${asked.id}/run`);
        const wanted = todo[i].missing.length;
        now.done += wanted; now.saved += result.kept; now.failed += Math.max(wanted - result.kept, 0);
        setRun({ ...now });
        inARow = result.status === "failed" ? inARow + 1 : 0;
        if (inARow >= FAILS_IN_A_ROW) { setError(t("The AI did not answer several times, so we stopped. Try again later.")); break; }
      }
    } catch (e) { setError(failure(e)); }
    setRun({ ...now, over: true });
    onDrafted();
  };
  const close = () => { stop.current = true; onClose(); };
  const groups = plan ? toDraft(plan) : [];
  const today = plan ? Math.min(groups.length, plan.left_today) : 0;

  return (
    <Modal title={t("Messages by treatment")} sub={t("For each reason you write and each kind of treatment your clinic's services fall into: one text and one email to approve. Injectables share one set.")}
      onClose={busy ? () => {} : close}>
      {!plan ? loadError ? <div className="form-error" role="alert">{loadError}</div> : <Loading rows={2} height={32} /> : !plan.kinds.length ? (
        <p>{t("No kind of treatment is known for this clinic yet. Its services show here once it has imported its visits.")}</p>
      ) : (
        <>
          <p><strong>{plan.kinds.map((k) => t(TREATMENT[k] ?? k)).join(", ")}</strong></p>
          <p>{tn(plan.criteria, "{n} criteria", "{n} criteria")} · {tn(messages(groups), "{n} message to draft", "{n} messages to draft")}</p>
          {!plan.ai_on && <p className="form-error">{t("The AI is switched off right now. When it is on, it drafts from fixed choices, never from patient data.")}</p>}
          {plan.ai_on && groups.length > plan.left_today && <p className="table__sub">{t("The AI can be asked {n} more times today, once for each group. Start again tomorrow for the rest.", { n: plan.left_today })}</p>}
          <p className="table__sub">{t("The AI gets fixed choices only, such as the kind of treatment. For injectables and other sensitive treatments it does not get the kind. It gets nothing about any patient or the clinic. You approve what it writes.")}</p>
        </>
      )}
      {run && (
        <p role="status" aria-live="polite">
          <strong>{t("{done} of {total} messages done", { done: run.done, total: run.total })}</strong> · {t("{saved} waiting for your approval", { saved: run.saved })}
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
