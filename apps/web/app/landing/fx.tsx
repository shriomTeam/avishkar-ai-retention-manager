"use client";
import { useEffect } from "react";

/* Pointer effects from the design: a light that follows the cursor on cards and the hero, and buttons that lean towards the cursor.
   Skipped when the visitor asks for reduced motion. */
export default function LandingFx() {
  useEffect(() => {
    try {
      if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    } catch { return; }
    const SPOT = ".lp-hero,.lp-bc,.lp-step,.lp-pillar,.lp-seccard,.lp-card--hover";
    const move = (e: PointerEvent) => {
      const t = e.target as Element | null;
      if (!t || !t.closest) return;
      const s = t.closest(SPOT) as HTMLElement | null;
      if (s) {
        const r = s.getBoundingClientRect();
        s.style.setProperty("--mx", e.clientX - r.left + "px");
        s.style.setProperty("--my", e.clientY - r.top + "px");
      }
      const m = t.closest(".lp-gbtn") as HTMLElement | null;
      if (m) {
        const r = m.getBoundingClientRect();
        m.style.setProperty("--bx", ((e.clientX - (r.left + r.width / 2)) * 0.18).toFixed(1) + "px");
        m.style.setProperty("--by", ((e.clientY - (r.top + r.height / 2)) * 0.28).toFixed(1) + "px");
      }
    };
    const out = (e: PointerEvent) => {
      const t = e.target as Element | null;
      const m = t && t.closest ? (t.closest(".lp-gbtn") as HTMLElement | null) : null;
      if (m && !(e.relatedTarget instanceof Node && m.contains(e.relatedTarget))) {
        m.style.setProperty("--bx", "0px");
        m.style.setProperty("--by", "0px");
      }
    };
    document.addEventListener("pointermove", move, { passive: true });
    document.addEventListener("pointerout", out, { passive: true });
    return () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerout", out);
    };
  }, []);
  return null;
}
