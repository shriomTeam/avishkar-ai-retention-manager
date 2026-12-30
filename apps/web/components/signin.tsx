"use client";
import Link from "next/link";
import Script from "next/script";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { post, useApi } from "@/lib/api";
import { LangToggle, tr, useT } from "@/lib/i18n";

type Mfa = { step: "enroll" | "code"; ticket: string; qr?: string; secret?: string };
type Cfg = { mode: "dev" | "google"; google_client_id: string; region?: "us" | "eu"; other_region_url?: string };
type Gsi = { accounts: { id: {
  initialize: (o: { client_id: string; callback: (r: { credential: string }) => void }) => void;
  renderButton: (el: HTMLElement, o: Record<string, unknown>) => void;
} } };
declare global { interface Window { google?: Gsi } }

/** Sign-in card used by the clinic login and the platform admin login. `prefix` is the API path before /auth. */
export function SignIn({ title, sub, prefix, redirectTo, devEmail }: {
  title: string; sub: string; prefix: string; redirectTo: string; devEmail: string;
}) {
  const router = useRouter();
  const { t } = useT();
  const { data: cfg, error: cfgError } = useApi<Cfg>("/auth/config");
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState(devEmail);
  const [busy, setBusy] = useState(false);
  const btn = useRef<HTMLDivElement>(null);
  const [gsiReady, setGsiReady] = useState(false);
  const [mfa, setMfa] = useState<Mfa | null>(null);
  const [code, setCode] = useState("");

  useEffect(() => {
    if (cfg?.mode !== "google" || !gsiReady || !cfg.google_client_id || !btn.current) return;
    window.google!.accounts.id.initialize({
      client_id: cfg.google_client_id,
      callback: async (resp) => {
        try {
          setBusy(true);
          setError(null);
          const res = await post<{ mfa?: Mfa }>(`${prefix}/auth/google`, { credential: resp.credential });
          if (res.mfa) { setMfa(res.mfa); setBusy(false); }
          else router.push(redirectTo);
        } catch (e) {
          setError(e instanceof Error ? e.message : tr("Sign in failed"));
          setBusy(false);
        }
      },
    });
    window.google!.accounts.id.renderButton(btn.current, { theme: "outline", size: "large", text: "signin_with", width: 300 });
  }, [cfg, gsiReady, router, prefix, redirectTo]);

  const sendCode = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await post(`${prefix}/auth/mfa`, { ticket: mfa!.ticket, code });
      router.push(redirectTo);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Sign in failed"));
      setCode(""); setBusy(false);
    }
  };

  const devLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await post(`${prefix}/auth/dev-login`, { email });
      router.push(redirectTo);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Sign in failed"));
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <LangToggle className="langtoggle--corner" />
      {cfg?.mode === "google" && <Script src="https://accounts.google.com/gsi/client" strategy="afterInteractive" onLoad={() => setGsiReady(true)} />}
      <div className="login__card">
        <div className="brand"><div className="brand__mark">∞</div><div className="brand__name">avishkar</div></div>
        <h1 className="h1" style={{ fontSize: 20 }}>{t(title)}</h1>
        <p className="login__tag">{t(sub)}</p>
        {cfgError && <div className="form-error">{cfgError}</div>}
        {cfg?.mode === "google" && <div ref={btn} style={{ display: mfa ? "none" : "flex", justifyContent: "center", minHeight: 44 }} />}
        {mfa && (
          <form onSubmit={sendCode}>
            {mfa.step === "enroll" && (
              <>
                <p>{t("Scan this with an authenticator app, then type the 6-digit code.")}</p>
                {/* eslint-disable-next-line @next/next/no-img-element -- a data URI made by our server */}
                <img src={mfa.qr} alt={t("QR code for your authenticator app")} style={{ display: "block", margin: "0 auto" }} />
                <p style={{ wordBreak: "break-all", fontSize: 13 }}>{t("Or type this key:")} <code>{mfa.secret}</code></p>
              </>
            )}
            <label className="field" style={{ textAlign: "left" }}>
              {t("Code from your authenticator app")}
              <input className="input" value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" autoComplete="one-time-code" minLength={6} maxLength={10} required autoFocus />
            </label>
            <button className="cta-btn" style={{ marginTop: 16, width: "100%" }} disabled={busy}>{t("Sign in")}</button>
            <button type="button" className="conn__btn" style={{ marginTop: 8 }} onClick={() => { setMfa(null); setCode(""); setError(null); }}>{t("Start again")}</button>
          </form>
        )}
        {cfg?.mode === "dev" && (
          <form onSubmit={devLogin}>
            <label className="field" style={{ textAlign: "left" }}>
              {t("Email (local development only)")}
              <input className="input" value={email} onChange={(e) => setEmail(e.target.value)} type="text" required />
            </label>
            <button className="cta-btn" style={{ marginTop: 16, width: "100%" }} disabled={busy}>{t("Continue")}</button>
          </form>
        )}
        {error && <div className="form-error" role="alert">{error}</div>}
        {cfg?.other_region_url && (
          <p className="login__tag" style={{ marginTop: 16, marginBottom: 0 }}>
            <a href={`${cfg.other_region_url}/login`}>{cfg.region === "eu" ? t("Clinic in the United States? Sign in on the US site") : t("Clinic in Europe? Sign in on the EU site")}</a>
          </p>
        )}
      </div>
      <p className="login__foot">{t("Sign in with the Google account your clinic owner added. Need access? Ask your clinic owner to add you under Settings › Team.")} <Link href="/privacy">{t("Privacy policy")}</Link> · <Link href="/terms">{t("Terms")}</Link></p>
    </div>
  );
}
