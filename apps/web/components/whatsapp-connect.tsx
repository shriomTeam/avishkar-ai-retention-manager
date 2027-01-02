"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { WhatsAppConsent, WhatsAppReady, type WhatsAppStatus } from "@/components/channel-modals";
import { useToast } from "@/components/toast";
import { Loading, Modal } from "@/components/ui";
import { locale, useT } from "@/lib/i18n";

/* Connect a clinic's own WhatsApp number through Meta's Embedded Signup.
   The browser only opens Meta's window and passes on what it returns. The server checks every id with Meta. */

export type WaState = "unavailable" | "not_connected" | "connecting" | "connected" | "needs_attention" | "needs_reconnect";
type Cfg = { available: boolean; mode: "meta" | "mock" | "off"; app_id: string; config_id: string; graph_version: string };
type Status = {
  state: WaState; display_number?: string | null; verified_name?: string | null; coexistence?: boolean;
  failed_step?: string | null; error?: string | null; needs_pin?: boolean; reconnect_by?: string | null;  // set when Meta's access ends soon
};
type Phase = "idle" | "waiting" | "saving" | "cancelled" | "error";
type Fb = {
  init: (o: object) => void;
  login: (cb: (r: { authResponse?: { code?: string } | null }) => void, o: object) => void;
};
declare global { interface Window { FB?: Fb; fbAsyncInit?: () => void } }

/** Meta sends its window's messages from facebook.com. Anything from another origin is ignored. */
export const isMetaOrigin = (origin: string) => {
  try {
    const u = new URL(origin);
    return u.protocol === "https:" && (u.hostname === "facebook.com" || u.hostname.endsWith(".facebook.com"));
  } catch { return false; }
};

let sdkPromise: Promise<void> | null = null;
function loadSdk(cfg: Cfg): Promise<void> {
  if (sdkPromise) return sdkPromise;
  sdkPromise = new Promise<void>((resolve, reject) => {
    window.fbAsyncInit = () => { window.FB?.init({ appId: cfg.app_id, autoLogAppEvents: true, xfbml: false, version: cfg.graph_version }); resolve(); };
    const s = document.createElement("script");
    s.src = "https://connect.facebook.net/en_US/sdk.js";
    s.async = true; s.defer = true; s.crossOrigin = "anonymous";
    s.onerror = () => { sdkPromise = null; reject(new Error("sdk")); };
    document.body.appendChild(s);
  });
  return sdkPromise;
}

/** Pretend Meta windows for a laptop. The server's mock mode understands these codes. */
const MOCK = [
  ["mock-ok", "Everything works"], ["mock-subscribe-fails", "Webhook step fails once"], ["mock-register-fails", "Registration fails once"],
  ["mock-pin-needed", "The number has its own PIN (123456)"], ["mock-expired", "The code expired"], ["mock-no-access", "No access to the account"],
  ["mock-wrong-account", "The number is not on the account"], ["mock-revoked", "Meta refuses the token"], ["cancel", "Close the window"],
] as const;

/** After the connection: how many messages can go out, and what the clinic's consent covers. */
function Sending({ canEdit }: { canEdit: boolean }) {
  const { t } = useT();
  const toast = useToast();
  const { data, error, reload } = useApi<WhatsAppStatus>("/whatsapp");
  const [busy, setBusy] = useState(false);
  const cover = async (on: boolean) => {
    if (!data) return;
    setBusy(true);
    try {
      await api("/whatsapp", { method: "PUT", body: JSON.stringify({ number: data.number ?? data.managed_number, covered_by_sms: on }) });
      toast(t("WhatsApp saved.")); await reload();
    } catch (e) { toast(e instanceof Error ? e.message : t("Could not save"), true); }
    setBusy(false);
  };
  if (error) return <div className="form-error" role="alert">{error}</div>;
  if (!data) return <Loading rows={1} height={40} />;
  return (
    <>
      {data.needs_admin && <p style={{ fontSize: 13, color: "var(--badge-critical)" }} role="alert">{t("WhatsApp messages do not go out right now. Ask your Avishkar administrator to check the connection.")}</p>}
      <WhatsAppReady data={data} />
      <WhatsAppConsent checked={data.covered_by_sms} disabled={!canEdit || busy} ownOnly={data.own_consent_only} onChange={(on) => void cover(on)} />
    </>
  );
}

export function WhatsAppModal({ owner, canEdit, onClose, onDone }: { owner: boolean; canEdit: boolean; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const toast = useToast();
  const cfg = useApi<Cfg>("/whatsapp/connect/config");
  const st = useApi<Status>("/whatsapp/connect");
  const [phase, setPhase] = useState<Phase>("idle");
  const [err, setErr] = useState<string | null>(null);
  const [dial, setDial] = useState("");
  const [phone, setPhone] = useState("");
  const [pin, setPin] = useState("");
  const [scenario, setScenario] = useState<string>("mock-ok");
  const [confirmOff, setConfirmOff] = useState(false);
  const [confirmMove, setConfirmMove] = useState(false);
  const [busy, setBusy] = useState(false);
  const got = useRef<{ code?: string; waba?: string; phone?: string }>({});
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const bad = (m: string) => { setErr(m); setPhase("error"); };

  const stop = useCallback(() => { if (timer.current) clearTimeout(timer.current); timer.current = null; }, []);
  useEffect(() => stop, [stop]);

  const save = useCallback(async () => {
    const g = got.current;
    if (!g.code || !g.waba || !g.phone) return;
    stop(); setPhase("saving"); setErr(null);
    got.current = {};
    try {
      const r = await post<Status>("/whatsapp/connect", { code: g.code, waba_id: g.waba, phone_number_id: g.phone, coexistence: false });
      setPhase("idle"); st.reload(); onDone();
      if (r.state === "connected") toast(t("WhatsApp connected."));
    } catch (e) { bad(e instanceof Error ? e.message : t("Could not connect WhatsApp")); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stop]);

  const gotCode = (code: string) => {
    got.current.code = code;
    if (got.current.waba) void save();
    else { stop(); timer.current = setTimeout(() => bad(t("Meta did not finish the sign-in. Try again.")), 20000); }
  };
  const gotIds = (waba: string, phoneId: string) => {
    got.current.waba = waba; got.current.phone = phoneId;
    if (got.current.code) void save();
  };
  const cancelled = () => { stop(); got.current = {}; setPhase("cancelled"); };

  // Meta's window reports its progress with postMessage. Only messages from Meta's own origin count.
  useEffect(() => {
    if (cfg.data?.mode !== "meta") return;
    const onMessage = (e: MessageEvent) => {
      if (!isMetaOrigin(e.origin)) return;
      let d: { type?: string; event?: string; data?: { waba_id?: string; messaging_account_ids?: string[]; phone_number_id?: string } };
      try { d = typeof e.data === "string" ? JSON.parse(e.data) : e.data; } catch { return; }
      if (!d || d.type !== "WA_EMBEDDED_SIGNUP") return;
      if (d.event === "FINISH") {
        // Embedded Signup v4 sends waba_id, v5 a list of account ids.
        const waba = d.data?.waba_id ?? d.data?.messaging_account_ids?.[0], phoneId = d.data?.phone_number_id;
        if (waba && phoneId) gotIds(String(waba), String(phoneId));
        else bad(t("Meta did not return the WhatsApp account. Try again."));
      } else if (d.event === "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING") {
        stop(); got.current = {};
        bad(t("Keeping the number in the WhatsApp Business app is not available yet. Use a number that is not in that app."));
      } else if (d.event === "CANCEL") cancelled();
      else if (d.event === "ERROR") bad(t("Meta reported a problem. Try again."));
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cfg.data?.mode]);

  const start = async () => {
    if (!cfg.data?.available) return;
    setErr(null); got.current = {}; setPhase("waiting");
    if (cfg.data.mode === "mock") {
      if (scenario === "cancel") return cancelled();
      gotIds("mock-waba-1", "mock-phone-1");
      gotCode(scenario);
      return;
    }
    try { await loadSdk(cfg.data); } catch { return bad(t("Could not load Meta's sign-in. Check your connection and try again.")); }
    const digits = phone.replace(/\D/g, ""), code = dial.replace(/\D/g, "");
    const business = digits && code ? { phone: { code: Number(code), number: digits } } : undefined;
    window.FB!.login((r) => {
      const c = r.authResponse?.code;
      if (c) gotCode(c);
      else if (!got.current.waba) cancelled();
    }, {
      config_id: cfg.data.config_id, response_type: "code", override_default_response_type: true,
      extras: { setup: business ? { business } : {}, sessionInfoVersion: "3" },
    });
  };

  const retry = async (withPin?: string, move = false) => {
    setBusy(true); setErr(null); setConfirmMove(false);
    try { await post("/whatsapp/connect/retry", { ...(withPin ? { pin: withPin } : {}), move }); setPin(""); st.reload(); onDone(); }
    catch (e) { setErr(e instanceof Error ? e.message : t("Could not retry")); }
    setBusy(false);
  };
  const disconnect = async () => {
    setBusy(true); setErr(null);
    try { await post("/whatsapp/connect/disconnect"); setConfirmOff(false); st.reload(); onDone(); toast(t("WhatsApp disconnected.")); }
    catch (e) { setErr(e instanceof Error ? e.message : t("Could not disconnect")); }
    setBusy(false);
  };

  const s = st.data, c = cfg.data;
  const connecting = phase === "waiting" || phase === "saving";
  const notAvailable = c && !c.available && (!s || s.state === "unavailable" || s.state === "not_connected");
  const offer = !!c?.available && (!s || s.state === "not_connected" || s.state === "unavailable" || s.state === "needs_reconnect" || !!s.reconnect_by);

  return (
    <Modal title={t("WhatsApp Business")} sub={t("Connect the phone number your clinic will use for WhatsApp. It must not be in use on WhatsApp or the WhatsApp Business app. It needs to receive a code by SMS or phone call. Avishkar never sees your WhatsApp password.")} onClose={onClose}>
      {(cfg.loading || st.loading) && !s ? <div style={{ marginTop: 16 }}><Loading rows={1} height={60} /></div> : (
        <>
          {notAvailable && <p style={{ fontSize: 14 }} role="status">{t("WhatsApp is not available yet. Your Avishkar administrator has not turned it on.")}</p>}
          {c?.mode === "mock" && <p className="table__sub" style={{ textTransform: "none", letterSpacing: 0 }}>{t("Test mode: Meta is simulated. Nothing leaves this computer.")}</p>}

          {s?.state === "connected" && (
            <>
              <div className="breakdown" style={{ marginTop: 12 }}>
                <div className="breakdown__row"><span className="breakdown__label">{t("Number")}</span><span className="breakdown__value">{s.display_number ?? "—"}</span></div>
                <div className="breakdown__row"><span className="breakdown__label">{t("Name shown to patients")}</span><span className="breakdown__value">{s.verified_name ?? "—"}</span></div>
                <div className="breakdown__row"><span className="breakdown__label">{t("Also in the WhatsApp Business app")}</span><span className="breakdown__value">{s.coexistence ? t("Yes") : t("No")}</span></div>
              </div>
              {s.reconnect_by && <p style={{ fontSize: 13, color: "var(--badge-critical)" }} role="alert">{t("Meta's access ends on {date}. Sign in with Meta again before then, or WhatsApp messages stop.", { date: new Date(s.reconnect_by).toLocaleDateString(locale(), { day: "numeric", month: "long" }) })}</p>}
              <p style={{ fontSize: 13 }}>
                {t("Meta bills your clinic for WhatsApp messages. Add a payment method in WhatsApp Manager (Overview, then Add payment method), or messages stop.")}{" "}
                <a href="https://business.facebook.com/wa/manage/home/" target="_blank" rel="noreferrer">{t("Open WhatsApp Manager")}</a>
              </p>
              <Sending canEdit={canEdit} />
              {owner && !confirmOff && <div className="modal__actions"><button className="conn__btn" onClick={() => setConfirmOff(true)}>{t("Disconnect")}</button></div>}
              {owner && confirmOff && (
                <div className="state" style={{ marginTop: 12, textAlign: "left" }} role="alertdialog" aria-label={t("Disconnect WhatsApp")}>
                  <div className="state__title">{t("Disconnect WhatsApp?")}</div>
                  <div>{t("Cards no longer offer WhatsApp, and messages that are approved but not sent yet are stopped. Your number and chats stay with you at Meta.")}</div>
                  <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
                    <button className="conn__btn" disabled={busy} onClick={() => setConfirmOff(false)}>{t("Cancel")}</button>
                    <button className="conn__btn conn__btn--primary" disabled={busy} onClick={disconnect}>{busy ? t("Saving…") : t("Disconnect")}</button>
                  </div>
                </div>
              )}
            </>
          )}

          {s?.state === "needs_attention" && (
            <div className="state" style={{ marginTop: 12, textAlign: "left" }} role="alert">
              <div className="state__title">{t("Almost connected")}</div>
              <div>{s.needs_pin
                ? t("This number already has a two-step verification PIN. Enter it to finish.")
                : s.error === "webhook_elsewhere" ? t("This WhatsApp number is connected to another Avishkar site. Patients' messages go there, and nothing is sent from here.")
                : s.error === "webhook_retry" ? t("Meta is not answering right now. We try again every few minutes, and nothing you approved is lost.")
                : s.error === "account_restricted" ? t("Meta has limited this WhatsApp account. Check it in WhatsApp Manager, then try again.")
                : s.failed_step === "check" ? t("We could not check this WhatsApp account with Meta. Try again in a minute.")
                : s.failed_step === "subscribe" ? t("Meta did not confirm the connection. Nothing is connected yet.")
                : t("The number could not be registered. Nothing is connected yet.")}</div>
              {owner && (
                <>
                  {s.needs_pin && (
                    <label className="field" style={{ marginTop: 12 }}>{t("Two-step verification PIN")}
                      <input className="input" inputMode="numeric" autoComplete="off" pattern="\d{6}" maxLength={6} value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} />
                    </label>
                  )}
                  <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
                    <button className="conn__btn conn__btn--primary" disabled={busy || (!!s.needs_pin && pin.length !== 6)} onClick={() => s.error === "webhook_elsewhere" ? setConfirmMove(true) : retry(s.needs_pin ? pin : undefined)}>{busy ? t("Trying…") : t("Try again")}</button>
                    <button className="conn__btn" disabled={busy} onClick={() => setConfirmOff(true)}>{t("Disconnect")}</button>
                  </div>
                  {confirmMove && s.error === "webhook_elsewhere" && (
                    <div style={{ marginTop: 12 }} role="alertdialog" aria-label={t("Move the number to this site?")}>
                      <div className="state__title">{t("Move the number to this site?")}</div>
                      <div>{t("The other site will stop receiving this number's messages and stop sending from it. Only do this if your clinic works here now.")}</div>
                      <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
                        <button className="conn__btn" disabled={busy} onClick={() => setConfirmMove(false)}>{t("Cancel")}</button>
                        <button className="conn__btn conn__btn--primary" disabled={busy} onClick={() => retry(undefined, true)}>{t("Yes, move it here")}</button>
                      </div>
                    </div>
                  )}
                  {confirmOff && <div style={{ marginTop: 12 }}><button className="conn__btn conn__btn--primary" disabled={busy} onClick={disconnect}>{t("Yes, disconnect")}</button></div>}
                </>
              )}
            </div>
          )}

          {s?.state === "needs_reconnect" && (
            <div className="state" style={{ marginTop: 12, textAlign: "left" }} role="alert">
              <div className="state__title">{t("Needs reconnect")}</div>
              <div>{t("Meta no longer accepts this connection. Sign in with Meta again to fix it.")}</div>
            </div>
          )}

          {owner && offer && (
            <>
              {c?.mode === "mock" ? (
                <label className="field">{t("What should the pretend Meta window do?")}
                  <select className="input" value={scenario} onChange={(e) => setScenario(e.target.value)} disabled={connecting}>
                    {MOCK.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
                  </select>
                </label>
              ) : (
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <label className="field" style={{ flex: "0 0 96px" }}>{t("Country code")}
                    <input className="input" inputMode="numeric" placeholder="+33" maxLength={5} value={dial} disabled={connecting} onChange={(e) => setDial(e.target.value.replace(/[^\d+]/g, ""))} />
                  </label>
                  <label className="field" style={{ flex: "1 1 160px" }}>{t("Phone number (optional)")}
                    <input className="input" type="tel" inputMode="tel" placeholder="6 12 34 56 78" value={phone} disabled={connecting} onChange={(e) => setPhone(e.target.value)} />
                  </label>
                </div>
              )}
              {phase === "waiting" && <p style={{ fontSize: 13 }} role="status" aria-live="polite">{t("Finish the steps in the Meta window…")}</p>}
              {phase === "saving" && <p style={{ fontSize: 13 }} role="status" aria-live="polite">{t("Checking your account with Meta…")}</p>}
              {phase === "cancelled" && <p style={{ fontSize: 13 }} role="status">{t("You closed the Meta window before the end. Nothing was connected.")}</p>}
              <div className="modal__actions">
                <button className="conn__btn conn__btn--primary" disabled={connecting} onClick={start}>
                  {connecting ? t("Connecting…") : s?.state === "needs_reconnect" || s?.reconnect_by ? t("Reconnect") : phase === "cancelled" || phase === "error" ? t("Try again") : t("Connect WhatsApp")}
                </button>
              </div>
            </>
          )}
          {!owner && !notAvailable && s?.state !== "connected" && <p className="table__sub" style={{ textTransform: "none", letterSpacing: 0, marginTop: 12 }}>{t("Only an owner can connect WhatsApp.")}</p>}
          {(err || st.error || cfg.error) && <div className="form-error" role="alert">{err ?? st.error ?? cfg.error}</div>}
        </>
      )}
      <div className="modal__actions"><button className="conn__btn" onClick={onClose}>{t("Close")}</button></div>
    </Modal>
  );
}
