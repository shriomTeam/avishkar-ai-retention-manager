"use client";
import { use, useEffect, useState } from "react";
import { api, post } from "@/lib/api";
import { useT } from "@/lib/i18n";

type Info = { clinic: string; test?: boolean; already?: boolean; channel?: "email" | "sms" };

// Opening this page never unsubscribes anyone (mail scanners open every link). Only the button does.
export default function UnsubscribePage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = use(params);
  const { t } = useT();
  const [info, setInfo] = useState<Info | null>(null);
  const [state, setState] = useState<"loading" | "ask" | "done" | "bad">("loading");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const sms = info?.channel === "sms";

  useEffect(() => {
    api<Info>(`/unsubscribe/${encodeURIComponent(token)}`)
      .then((i) => { setInfo(i); setState(i.already ? "done" : "ask"); })
      .catch(() => setState("bad"));
  }, [token]);

  const confirm = async () => {
    setBusy(true); setErr(null);
    try { await post(`/unsubscribe/${encodeURIComponent(token)}`); setState("done"); }
    catch { setErr(t("Something went wrong. Please try again.")); }
    finally { setBusy(false); }
  };

  return (
    <main style={{ maxWidth: 480, margin: "12vh auto", padding: "0 20px", textAlign: "center" }}>
      {state === "loading" && <p>…</p>}
      {state === "bad" && <><h1 className="h1">{t("This link is not valid")}</h1><p>{t("It may be incomplete. Use the link from the most recent message, or contact the clinic and they will remove you.")}</p></>}
      {state === "ask" && info && (
        <>
          <h1 className="h1">{sms ? t("Unsubscribe from text messages?") : t("Unsubscribe from emails?")}</h1>
          <p>{sms ? t("You will no longer receive marketing text messages from {clinic}.", { clinic: info.clinic }) : info.clinic ? t("You will no longer receive marketing emails from {clinic}.", { clinic: info.clinic }) : t("You will no longer receive marketing emails.")}</p>
          {info.test && <p style={{ color: "var(--av-text-muted)" }}>{t("This is a test link from a preview. Nothing will change.")}</p>}
          {err && <div className="form-error" role="alert">{err}</div>}
          <button className="conn__btn conn__btn--primary" disabled={busy} onClick={confirm}>{busy ? t("Please wait…") : t("Confirm unsubscribe")}</button>
        </>
      )}
      {state === "done" && (
        <>
          <h1 className="h1">{info?.test ? t("Test link") : t("You are unsubscribed")}</h1>
          <p>{info?.test ? t("This was a test link from a preview. No one was unsubscribed.") : sms ? t("You will not receive any more marketing text messages from us.") : t("You will not receive any more marketing emails from us. Appointment reminders may still be sent.")}</p>
        </>
      )}
    </main>
  );
}
