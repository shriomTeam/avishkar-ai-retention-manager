"use client";
import { useCallback, useEffect, useState } from "react";
import { currentLang, tr } from "@/lib/i18n";
import { serverText } from "@/lib/servertext";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const r = await fetch(`/api${path}`, {
    credentials: "same-origin",
    ...init,
    // FormData (file uploads) sets its own multipart content type with the boundary.
    headers: init.body instanceof FormData ? { ...(init.headers || {}) } : { "content-type": "application/json", ...(init.headers || {}) },
  });
  if (r.status === 401 && typeof window !== "undefined") {
    const admin = path.startsWith("/admin");
    const login = admin ? "/admin/login" : "/login";
    if (!window.location.pathname.startsWith(login) && !path.includes("/auth/")) window.location.href = login;
  }
  if (!r.ok) {
    let msg = tr("Request failed ({status})", { status: r.status });
    try {
      const j = await r.json();
      if (typeof j.detail === "string") msg = serverText(currentLang(), j.detail);  // the API writes English
      else if (Array.isArray(j.detail) && j.detail.length) {
        // FastAPI validation errors: show the first one in plain words
        const d = j.detail[0];
        const field = Array.isArray(d.loc) ? String(d.loc[d.loc.length - 1]).replace(/_/g, " ") : "";
        msg = `${field ? field[0].toUpperCase() + field.slice(1) + ": " : ""}${String(d.msg).replace(/^Value error, /, "")}`;
      }
    } catch {
      /* keep the default message */
    }
    throw new ApiError(r.status, msg);
  }
  return (r.status === 204 ? null : await r.json()) as T;
}

export function post<T = unknown>(path: string, body?: unknown) {
  return api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
}

/** Load data from the API. reload() fetches again. A null path means "do not load". */
export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(path !== null);
  const load = useCallback(async () => {
    if (path === null) return;
    setLoading(true);
    try {
      setData(await api<T>(path));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : tr("Something went wrong"));
    } finally {
      setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    void load();
  }, [load]);
  return { data, error, loading, reload: load };
}

let currency = "USD";  // the clinic's, set by the app layout before the pages render
export const setCurrency = (code: string | undefined) => { currency = code || "USD"; };

export const money = (n: number) =>
  Math.round(n).toLocaleString(currentLang() === "fr" ? "fr-FR" : "en-US",
    { style: "currency", currency, currencyDisplay: "narrowSymbol", maximumFractionDigits: 0, minimumFractionDigits: 0 });

export function ago(iso: string | null | undefined): string {
  if (!iso) return tr("never");
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return tr("just now");
  if (s < 3600) return tr("{n} min ago", { n: Math.floor(s / 60) });
  if (s < 86400) return tr("{n} h ago", { n: Math.floor(s / 3600) });
  return tr("{n} d ago", { n: Math.floor(s / 86400) });
}
