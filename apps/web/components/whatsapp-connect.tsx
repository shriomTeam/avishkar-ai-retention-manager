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
type Cfg = { available: boolean; mode: "meta" | "mock" | "off"; app_id: string; config_id: string; graph_version: string; coexistence?: boolean };
type SyncState = "pending" | "sending" | "requested" | "failed" | "unconfirmed" | "expired" | "declined";
type Status = {
  state: WaState; display_number?: string | null; verified_name?: string | null; coexistence?: boolean;
  sync?: { contacts: SyncState; history: SyncState; deadline: string } | null;  // a number that stays in the Business app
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

/** The same for a number that stays in the WhatsApp Business app. */
const MOCK_APP = [
  ["mock-coex", "Everything works"], ["mock-coex-sync-fails", "Meta refuses each sync once"], ["mock-coex-sync-timeout", "Meta does not answer a sync"],
  ["mock-coex-sync-down", "Meta refuses every sync"], ["cancel", "Close the window"],
] as const;

/** What a clinic has to know before it keeps its number in the WhatsApp Business app. */
function BeforeYouKeep() {
  const { t } = useT();
  return (
    <div style={{ fontSize: 13, marginTop: 8 }}>
      <div className="state__title">{t("Before you continue")}</div>
      <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
        <li>{t("Update WhatsApp Business to version 2.24.17 or later.")}</li>
        <li>{t("You can no longer create broadcast lists. Existing ones become read-only.")}</li>
        <li>{t("Linked devices are signed out. You can link them again, except WhatsApp for Windows and Wear OS.")}</li>
        <li>{t("Disappearing messages, view-once and live location turn off in one-to-one chats.")}</li>
        <li>{t("Open the app on your phone regularly, or Meta may disconnect it (after about 14 days).")}</li>
        <li>{t("New messages on this number pass through Avishkar. We keep only those with your patients.")}</li>
        <li>{t("When WhatsApp asks about sharing chat history, you can say no. Avishkar does not keep old chats.")}</li>
      </ul>
    </div>
  );
}

/** The two syncs Meta wants within 24 hours. Nothing they bring is kept. */
function Syncs({ sync }: { sync: NonNullable<Status["sync"]> }) {
  const { t } = useT();
  const words: Record<SyncState, string> = {
    pending: t("Waiting to be sent"), sending: t("Sending…"), requested: t("Requested from Meta"), failed: t("Refused by Meta, we try again"),
    unconfirmed: t("Not confirmed by Meta"), expired: t("Not done in time"), declined: t("Not shared"),
  };
  const states = [sync.contacts, sync.history];
  return (
    <>
      <div className="breakdown" style={{ marginTop: 12 }}>
        <div className="breakdown__row"><span className="breakdown__label">{t("Contacts sync")}</span><span className="breakdown__value">{words[sync.contacts]}</span></div>
        <div className="breakdown__row"><span className="breakdown__label">{t("Chat history sync")}</span><span className="breakdown__value">{words[sync.history]}</span></div>
      </div>
      {states.some((x) => x === "pending" || x === "failed") && <p style={{ fontSize: 13 }} role="status">{t("Meta wants this done by {date}.", { date: new Date(sync.deadline).toLocaleString(locale(), { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }) })}</p>}
      {states.includes("unconfirmed") && <p style={{ fontSize: 13 }} role="alert">{t("Meta did not answer, so we do not know if the request arrived. It is not sent a second time.")}</p>}
      {states.includes("expired") && <p style={{ fontSize: 13, color: "var(--badge-critical)" }} role="alert">{t("The 24 hours have passed. Disconnect here and in the WhatsApp Business app, then connect again.")}</p>}
    </>
  );
}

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
  const [keep, setKeep] = useState(false);  // the number stays in the WhatsApp Business app
  const keepRef = useRef(false);
  const got = useRef<{ code?: string; waba?: string; phone?: string; app?: boolean }>({});
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const bad = (m: string) => { setErr(m); setPhase("error"); };

  const choose = useCallback((v: boolean) => { setKeep(v); keepRef.current = v; setScenario(v ? "mock-coex" : "mock-ok"); }, []);
  // A clinic that reconnects a number it keeps in the app starts with that choice.
  useEffect(() => { if (cfg.data?.coexistence && st.data?.coexistence) choose(true); }, [cfg.data?.coexistence, st.data?.coexistence, choose]);

  const stop = useCallback(() => { if (timer.current) clearTimeout(timer.current); timer.current = null; }, []);
  useEffect(() => stop, [stop]);

  const save = useCallback(async () => {
    const g = got.current;
    if (!g.code || !g.waba || (!g.phone && !g.app)) return;
    stop(); setPhase("saving"); setErr(null);
    got.current = {};
    try {
      const r = await post<Status>("/whatsapp/connect", { code: g.code, waba_id: g.waba, coexistence: !!g.app, ...(g.phone ? { phone_number_id: g.phone } : {}) });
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
  const gotIds = (waba: string, phoneId?: string, app = false) => {
    got.current.waba = waba; got.current.phone = phoneId; got.current.app = app;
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
        // Meta may leave out the number's id here. The server then asks Meta which number it is.
        const waba = d.data?.waba_id ?? d.data?.messaging_account_ids?.[0], phoneId = d.data?.phone_number_id;
        const problem = !cfg.data?.coexistence ? t("Keeping the number in the WhatsApp Business app is not available yet. Use a number that is not in that app.")
          : !keepRef.current ? t("This number is in the WhatsApp Business app. Choose to keep it in the app, then try again.")
          : !waba ? t("Meta did not return the WhatsApp account. Try again.") : null;
        if (problem) { stop(); got.current = {}; bad(problem); }
        else gotIds(String(waba), phoneId ? String(phoneId) : undefined, true);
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
      gotIds("mock-waba-1", "mock-phone-1", keep);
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
      extras: { setup: business ? { business } : {}, sessionInfoVersion: "3", ...(keep ? { featureType: "whatsapp_business_app_onboarding" } : {}) },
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

  // Which number may be connected depends on whether this site offers coexistence. Say nothing of it until we know.
  const intro = !c || (c.coexistence && !(owner && offer))
    ? t("Connect your clinic's own WhatsApp number through Meta. Avishkar never sees your WhatsApp password.")
    : c.coexistence
      ? t("Connect the phone number your clinic will use for WhatsApp. If it is in the WhatsApp Business app today, choose “Keep my number in the WhatsApp Business app” below. If it is not, choose “A number that is not in the WhatsApp Business app”: it must not be in use on WhatsApp, and it needs to receive a code by SMS or phone call. Avishkar never sees your WhatsApp password.")
      : t("Connect the phone number your clinic will use for WhatsApp. It must not be in use on WhatsApp or the WhatsApp Business app. It needs to receive a code by SMS or phone call. Avishkar never sees your WhatsApp password.");

  return (
    <Modal title={t("WhatsApp Business")} sub={intro} onClose={onClose}>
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
              {s.sync && <Syncs sync={s.sync} />}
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
                  {s.coexistence && <div style={{ marginTop: 8 }}>{t("To finish, also open WhatsApp Business on your phone: Settings > Account > Business Platform > Disconnect Account.")}</div>}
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
                : s.error === "on_business_app" ? (c?.coexistence
                  ? t("This number is in the WhatsApp Business app, so it was not registered. Disconnect, then connect again and choose to keep it in the app.")
                  : t("This number is in the WhatsApp Business app, so it was not registered. Disconnect, then connect a number that is not in that app."))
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
              {c?.coexistence && (
                <fieldset disabled={connecting} style={{ border: 0, padding: 0, margin: "12px 0", fontSize: 14 }}>
                  <legend className="table__sub" style={{ textTransform: "none", letterSpacing: 0 }}>{t("Which number do you want to connect?")}</legend>
                  <label style={{ display: "block", marginTop: 6 }}><input type="radio" name="wa-number" checked={!keep} onChange={() => choose(false)} /> {t("A number that is not in the WhatsApp Business app")}</label>
                  <label style={{ display: "block", marginTop: 6 }}><input type="radio" name="wa-number" checked={keep} onChange={() => choose(true)} /> {t("Keep my number in the WhatsApp Business app")}</label>
                </fieldset>
              )}
              {c?.coexistence && keep && <BeforeYouKeep />}
              {c?.mode === "mock" ? (
                <label className="field">{t("What should the pretend Meta window do?")}
                  <select className="input" value={scenario} onChange={(e) => setScenario(e.target.value)} disabled={connecting}>
                    {(keep ? MOCK_APP : MOCK).map(([v, label]) => <option key={v} value={v}>{label}</option>)}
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
