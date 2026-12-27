"use client";
import { useEffect } from "react";
import { api, post } from "@/lib/api";

const EVERY = 60_000;

/** Signs the person out of the screen when the server says the session is over, so patient data does not stay up.
 *  Input on the screen keeps the session alive; the server decides when it has been idle too long.
 *  `prefix`: "" for the clinic app, "/admin" for the platform admin. */
export function SessionGuard({ prefix = "" }: { prefix?: "" | "/admin" }) {
  useEffect(() => {
    let sent = 0;
    const active = () => {
      if (Date.now() - sent < EVERY) return;
      sent = Date.now();
      void post(`${prefix}/auth/activity`).catch(() => {});
    };
    // A 401 here sends the browser to the sign-in page (lib/api).
    const check = () => void api(`${prefix}/me`).catch(() => {});
    const events = ["pointerdown", "keydown", "wheel", "touchstart"] as const;
    events.forEach((e) => window.addEventListener(e, active, { passive: true }));
    const timer = setInterval(check, EVERY);
    const onShow = () => { if (document.visibilityState === "visible") check(); };  // a laptop that slept
    document.addEventListener("visibilitychange", onShow);
    return () => {
      events.forEach((e) => window.removeEventListener(e, active));
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onShow);
    };
  }, [prefix]);
  return null;
}
