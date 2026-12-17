"use client";
import Link from "next/link";
import Script from "next/script";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { post, useApi } from "@/lib/api";
import { LangToggle, tr, useT } from "@/lib/i18n";

type Cfg = { mode: "dev" | "google"; google_client_id: string };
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

  useEffect(() => {
    if (cfg?.mode !== "google" || !gsiReady || !cfg.google_client_id || !btn.current) return;
    window.google!.accounts.id.initialize({
      client_id: cfg.google_client_id,
      callback: async (resp) => {
        try {
          setBusy(true);
          await post(`${prefix}/auth/google`, { credential: resp.credential });
          router.push(redirectTo);
        } catch (e) {
          setError(e instanceof Error ? e.message : tr("Sign in failed"));
          setBusy(false);
        }
      },
    });
    window.google!.accounts.id.renderButton(btn.current, { theme: "outline", size: "large", text: "signin_with", width: 300 });
  }, [cfg, gsiReady, router, prefix, redirectTo]);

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
        <div className="brand"><img className="brand__logo" src="/logo.svg" alt="" width={44} height={44} /><div className="brand__name">avishkar</div></div>
        <h1 className="h1" style={{ fontSize: 20 }}>{t(title)}</h1>
        <p className="login__tag">{t(sub)}</p>
        {cfgError && <div className="form-error">{cfgError}</div>}
        {cfg?.mode === "google" && <div ref={btn} style={{ display: "flex", justifyContent: "center", minHeight: 44 }} />}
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
      </div>
      <p className="login__foot">{t("Sign in with the Google account your clinic owner added. Need access? Ask your clinic owner to add you under Settings › Team.")} <Link href="/privacy">{t("Privacy policy")}</Link> · <Link href="/terms">{t("Terms")}</Link></p>
    </div>
  );
}
