"use client";
import { useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";

export function Crumb({ items }: { items: string[] }) {
  return (
    <div className="crumb">
      {items.map((label, i) => (
        <span key={label}>
          {i > 0 && <span className="crumb__sep">›</span>}
          {label}
        </span>
      ))}
    </div>
  );
}

export function Metric({ label, value, delta, down, note, className }: { label: string; value: string; delta?: string | null; down?: boolean; note?: string | null; className?: string }) {
  return (
    <div className={`metric${className ? ` ${className}` : ""}`}>
      <div className="metric__label">{label}</div>
      <div className="metric__value">{value}</div>
      {delta ? <div className={`metric__delta${down ? " metric__delta--down" : ""}`}>{delta}</div> : null}
      {note ? <div className="metric__note">{note}</div> : null}
    </div>
  );
}

export function Chips<T extends string>({
  items, value, onChange,
}: { items: { key: T; label: string }[]; value: T; onChange: (k: T) => void }) {
  return (
    <div className="chips">
      {items.map((c) => (
        <button key={c.key} className={`chip${c.key === value ? " chip--active" : ""}`} onClick={() => onChange(c.key)}>
          {c.label}
        </button>
      ))}
    </div>
  );
}

/** A chip that opens a small menu, for the "By treatment ▾" style filters in the design. */
export function MenuChip({
  label, options, onPick, active,
}: { label: string; options: { key: string; label: string }[]; onPick: (k: string) => void; active?: boolean }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);
  return (
    <div className="menu-wrap" ref={ref}>
      <button className={`chip${active ? " chip--active" : ""}`} onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open}>
        {label} ▾
      </button>
      {open && (
        <div className="menu" role="menu">
          {options.map((o) => (
            <button key={o.key} role="menuitem" onClick={() => { onPick(o.key); setOpen(false); }}>{o.label}</button>
          ))}
        </div>
      )}
    </div>
  );
}

export function Loading({ rows = 3, height = 160 }: { rows?: number; height?: number }) {
  const { t } = useT();
  return (
    <div className="notes" aria-busy="true" aria-label={t("Loading")}>
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="skeleton" style={{ height }} />
      ))}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  const { t } = useT();
  return (
    <div className="state state--error" role="alert">
      <div className="state__title">{t("Could not load this page")}</div>
      <div>{message}</div>
      {onRetry && <button className="table__btn" onClick={onRetry}>{t("Try again")}</button>}
    </div>
  );
}

export function Empty({ title, text }: { title: string; text?: string }) {
  return (
    <div className="state">
      <div className="state__title">{title}</div>
      {text && <div>{text}</div>}
    </div>
  );
}

export function Modal({ title, sub, onClose, children, wide, head }: { title: string; sub?: string; onClose: () => void; children: React.ReactNode; wide?: boolean; head?: React.ReactNode }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal${wide ? " modal--wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        {head ? <div className="modal__head"><h2>{title}</h2>{head}</div> : <h2>{title}</h2>}
        {sub && <div className="sub" style={{ marginBottom: 0 }}>{sub}</div>}
        {children}
      </div>
    </div>
  );
}

export const pillClass = (t: string) => `risk-pill badge--${t}`;

/** The header of a Settings tab: a title, one line of help, and the tab's main buttons on the right. */
export function SectionHead({ title, sub, actions }: { title: string; sub?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className="section-head">
      <div className="section-head__text">
        <h2 className="section-head__title">{title}</h2>
        {sub && <div className="section-head__sub">{sub}</div>}
      </div>
      {actions && <div className="section-head__actions">{actions}</div>}
    </div>
  );
}
