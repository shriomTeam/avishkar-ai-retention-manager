"use client";
import { createContext, useCallback, useContext, useState } from "react";

type Toast = { id: number; text: string; error: boolean };
const Ctx = createContext<(text: string, error?: boolean) => void>(() => {});

export const useToast = () => useContext(Ctx);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, error = false) => {
    const id = Date.now() + Math.random();
    setItems((xs) => [...xs, { id, text, error }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 4500);
  }, []);
  return (
    <Ctx.Provider value={push}>
      {children}
      <div className="toast-wrap" role="status" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`toast${t.error ? " toast--error" : ""}`}>{t.text}</div>
        ))}
      </div>
    </Ctx.Provider>
  );
}
