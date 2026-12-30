"use client";
import { useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Loading, Modal } from "@/components/ui";
import { useT } from "@/lib/i18n";
import { useRegion } from "@/lib/region";

const fail = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);

/* ---------------------------------------------------------------- SMS (Twilio) */

type SmsStatus = { auto_reply: boolean; auto_reply_available: boolean; number_releasable: boolean | null; test_number: string | null; mode: "twilio" | "mock"; number: string | null; number_in_account: boolean | null; account: { status: string; type: string } | null; messaging_service: boolean };
type Pool = { numbers: { sid: string; number: string; label: string }[] };
type Found = { numbers: { number: string; locality: string | null; region: string | null }[]; monthly_price: number | null };

export function SmsModal({ owner, onClose, onDone }: { owner: boolean; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const eu = useRegion() === "eu";
  const { data, error, loading } = useApi<SmsStatus>("/sms");
  const [tab, setTab] = useState<"use" | "buy">("use");
  const toast = useToast();
  const [err, setErr] = useState<string | null>(null);

  const done = (msg: string) => { toast(msg); onDone(); };

  return (
    <Modal title={t("SMS sending number")} sub={t("Text messages to patients go out from this number.")} onClose={onClose}>
      {loading && !data ? <div style={{ marginTop: 16 }}><Loading rows={1} height={60} /></div> : error ? <div className="form-error" role="alert">{error}</div> : data && (
        <>
          <div className="breakdown" style={{ marginTop: 12 }}>
            <div className="breakdown__row"><span className="breakdown__label">{t("Sending number")}</span>
              <span className="breakdown__value">{data.number ?? t("None yet")}</span></div>
            <div className="breakdown__row"><span className="breakdown__label">Twilio</span>
              <span className="breakdown__value">{data.mode === "twilio" ? `${t("On")}${data.account ? ` · ${t("{type} account, {status}", { type: data.account.type, status: data.account.status })}` : ""}` : t("Test mode")}</span></div>
          </div>

          {data.mode === "mock" && (
            <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
              {t("Twilio is not turned on for this server, so messages are only logged. Ask your Avishkar administrator to turn it on.")}
            </p>
          )}
          {data.mode === "twilio" && data.number && data.number_in_account === false && (
            <p style={{ fontSize: 13, color: "var(--badge-critical)" }} role="alert">
              {t("{number} is not in your Twilio account, so text messages will fail. Choose or buy another number below.", { number: data.number })}
            </p>
          )}
          {data.mode === "twilio" && data.account?.type === "Trial" && (
            <p style={{ fontSize: 13, color: "var(--badge-high)" }}>{t("This is a Twilio trial account. It can send only to numbers you verified in Twilio.")}</p>
          )}
          {data.mode === "twilio" && !owner && <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("Only an owner can change the number.")}</p>}

          {data.auto_reply_available
            ? <AutoReply on={data.auto_reply} owner={owner} onDone={done} setErr={setErr} />
            : <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("Your team answers patient texts in Conversations. No AI reads them.")}</p>}

          {owner && data.number && <TestText key={data.test_number ?? ""} saved={data.test_number} live={data.mode === "twilio"} setErr={setErr} />}

          {eu && owner && (
            <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
              {t("French marketing texts go out from a sender name, not a phone number. Set it in Settings, under SMS sender.")}
            </p>
          )}
          {!eu && data.mode === "twilio" && owner && (
            <>
              <div className="chips" style={{ margin: "16px 0 8px" }}>
                <button className={`chip${tab === "use" ? " chip--active" : ""}`} onClick={() => { setTab("use"); setErr(null); }}>{t("Use an existing number")}</button>
                <button className={`chip${tab === "buy" ? " chip--active" : ""}`} onClick={() => { setTab("buy"); setErr(null); }}>{t("Buy a new number")}</button>
              </div>
              {tab === "use" ? <UseExisting current={data.number} onDone={done} setErr={setErr} /> : <BuyNew hasNumber={!!data.number} onDone={done} setErr={setErr} />}
              {tab === "use" && data.number && <ReleaseNumber number={data.number} releasable={data.number_releasable === true} onDone={done} setErr={setErr} />}
            </>
          )}
          {err && <div className="form-error" role="alert">{err}</div>}
        </>
      )}
      <div className="modal__actions"><button className="conn__btn" onClick={onClose}>{t("Close")}</button></div>
    </Modal>
  );
}

function AutoReply({ on, owner, onDone, setErr }: { on: boolean; owner: boolean; onDone: (m: string) => void; setErr: (m: string | null) => void }) {
  const { t } = useT();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const set = async (enabled: boolean) => {
    setBusy(true); setErr(null);
    try { await api("/sms/auto-reply", { method: "PUT", body: JSON.stringify({ enabled }) }); setConfirm(false); onDone(enabled ? t("Auto-reply is on.") : t("Auto-reply is off.")); }
    catch (e) { setErr(fail(e, t("Could not change auto-reply"))); }
    setBusy(false);
  };
  return (
    <div style={{ marginTop: 16 }}>
      <div className="table__sub" style={{ marginBottom: 6 }}>{t("Replies from patients")}</div>
      <div role="radiogroup" aria-label={t("Auto-reply")} style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
        <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 14 }}>
          <input type="radio" name="auto-reply" checked={!on} disabled={!owner || busy} onChange={() => { if (on) set(false); }} /> {t("Auto-reply off")}
        </label>
        <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 14 }}>
          <input type="radio" name="auto-reply" checked={on} disabled={!owner || busy} onChange={() => { if (!on) setConfirm(true); }} /> {t("Auto-reply on")}
        </label>
      </div>
      <p className="table__sub" style={{ textTransform: "none", letterSpacing: 0, marginTop: 6 }}>
        {on
          ? t("The AI answers simple booking questions at once, without your approval. Complaints, health, price and unclear messages always go to your team.")
          : t("The AI writes a draft reply. Your team approves it on the Today page before it is sent.")}
        {!owner && ` ${t("Only an owner can change this.")}`}
      </p>
      {confirm && (
        <div className="state" style={{ marginTop: 12, textAlign: "left" }} role="alertdialog" aria-label={t("Confirm auto-reply")}>
          <div className="state__title">{t("Turn on auto-reply?")}</div>
          <div>{t("The AI will message patients without your approval. It never answers complaints, health questions or prices. It replies at most 3 times a day to one patient. STOP is always honored. Every auto-reply is in the Audit log.")}</div>
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
            <button className="conn__btn" disabled={busy} onClick={() => setConfirm(false)}>{t("Cancel")}</button>
            <button className="conn__btn conn__btn--primary" disabled={busy} onClick={() => set(true)}>{busy ? t("Saving…") : t("Turn on")}</button>
          </div>
        </div>
      )}
    </div>
  );
}

function TestText({ saved, live, setErr }: { saved: string | null; live: boolean; setErr: (m: string | null) => void }) {
  const { t } = useT();
  const [to, setTo] = useState(saved ?? "");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      const r = await post<{ sent_to: string; provider: string }>("/sms/test", { to: to.trim() || null });
      toast(r.provider === "mock" ? t("Test mode: no text was sent.") : t("Test text sent to {to}.", { to: r.sent_to }));
    } catch (x) { setErr(fail(x, t("Could not send the test text"))); }
    setBusy(false);
  };
  return (
    <form onSubmit={send} style={{ marginTop: 16 }}>
      <label className="field" style={{ margin: 0 }}>{t("Send a test text to")}
        <div style={{ display: "flex", gap: 8 }}>
          <input className="input" type="tel" style={{ flex: 1 }} placeholder="+16025550123" value={to} onChange={(e) => setTo(e.target.value)} required={!saved} />
          <button className="conn__btn" disabled={busy || (!to.trim() && !saved)}>{busy ? t("Sending…") : t("Send test")}</button>
        </div>
        <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
          {saved ? `${t("The last number you used is filled in.")} ` : ""}{t("Use your own phone, in international format.")}{live ? "" : ` ${t("Test mode: nothing is delivered.")}`}
        </span>
      </label>
    </form>
  );
}

function UseExisting({ current, onDone, setErr }: { current: string | null; onDone: (m: string) => void; setErr: (m: string | null) => void }) {
  const { t } = useT();
  const { data, error, loading } = useApi<Pool>("/sms/numbers");
  const [busy, setBusy] = useState<string | null>(null);
  const use = async (sid: string) => {
    setBusy(sid); setErr(null);
    try { await post("/sms/use", { sid }); onDone(t("SMS number saved.")); }
    catch (e) { setErr(fail(e, t("Could not use this number"))); setBusy(null); }
  };
  if (loading && !data) return <Loading rows={1} height={48} />;
  if (error) return <div className="form-error" role="alert">{error}</div>;
  if (!data || data.numbers.length === 0)
    return <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("No free numbers are ready for clinics. Buy a new number in the other tab.")}</p>;
  return (
    <div className="breakdown">
      {data.numbers.map((n) => (
        <div className="breakdown__row" key={n.sid} style={{ alignItems: "center" }}>
          <span><strong>{n.number}</strong> <span className="table__sub">{n.label}</span></span>
          <button className="conn__btn conn__btn--primary" disabled={busy !== null || n.number === current} onClick={() => use(n.sid)}>
            {n.number === current ? t("In use") : busy === n.sid ? t("Saving…") : t("Use")}
          </button>
        </div>
      ))}
    </div>
  );
}

function ReleaseNumber({ number, releasable, onDone, setErr }: { number: string; releasable: boolean; onDone: (m: string) => void; setErr: (m: string | null) => void }) {
  const { t } = useT();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const release = async () => {
    setBusy(true); setErr(null);
    try { await post("/sms/release", { confirm_release: true }); onDone(t("Released {number} to Twilio.", { number })); }
    catch (e) { setErr(fail(e, t("Could not release this number"))); setBusy(false); }
  };
  return (
    <div style={{ marginTop: 12 }}>
      <div className="table__sub" style={{ marginBottom: 6 }}>{t("Number in use by this clinic")}</div>
      <div className="breakdown">
        <div className="breakdown__row" style={{ alignItems: "center" }}>
          <span><strong>{number}</strong></span>
          {releasable
            ? <button className="conn__btn" disabled={busy || confirm} onClick={() => setConfirm(true)}>{t("Release")}</button>
            : <span className="table__sub">{t("Release it in Twilio")}</span>}
        </div>
      </div>
      {confirm && (
        <div className="state" style={{ marginTop: 12, textAlign: "left" }} role="alertdialog" aria-label={t("Confirm release")}>
          <div className="state__title">{t("Release {number}?", { number })}</div>
          <div>{t("The number goes back to Twilio. You cannot get it back, and texts stop until you choose or buy another number. The monthly charge for it stops.")}</div>
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
            <button className="conn__btn" disabled={busy} onClick={() => setConfirm(false)}>{t("Cancel")}</button>
            <button className="conn__btn conn__btn--primary" disabled={busy} onClick={release}>{busy ? t("Releasing…") : t("Release number")}</button>
          </div>
        </div>
      )}
    </div>
  );
}

function BuyNew({ hasNumber, onDone, setErr }: { hasNumber: boolean; onDone: (m: string) => void; setErr: (m: string | null) => void }) {
  const { t, tx } = useT();
  const [area, setArea] = useState("");
  const [found, setFound] = useState<Found | null>(null);
  const [searching, setSearching] = useState(false);
  const [choice, setChoice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const search = async (e: React.FormEvent) => {
    e.preventDefault();
    setSearching(true); setErr(null); setChoice(null);
    try { setFound(await api<Found>(`/sms/available?area_code=${encodeURIComponent(area)}`)); }
    catch (x) { setErr(fail(x, t("Search failed"))); setFound(null); }
    setSearching(false);
  };
  const buy = async () => {
    if (!choice) return;
    setBusy(true); setErr(null);
    try { await post("/sms/buy", { phone_number: choice, confirm_monthly_charge: true, replace: hasNumber }); onDone(t("Bought {number}. It is now your sending number.", { number: choice })); }
    catch (x) { setErr(fail(x, t("Could not buy this number"))); setBusy(false); }
  };

  const price = found?.monthly_price;
  return (
    <div>
      <form onSubmit={search} style={{ display: "flex", gap: 8, alignItems: "end" }}>
        <label className="field" style={{ margin: 0, flex: 1 }}>{t("US area code")}
          <input className="input" inputMode="numeric" pattern="\d{3}" maxLength={3} placeholder="602" value={area} onChange={(e) => setArea(e.target.value.replace(/\D/g, ""))} required />
        </label>
        <button className="conn__btn conn__btn--primary" disabled={searching || area.length !== 3}>{searching ? t("Searching…") : t("Search")}</button>
      </form>

      {found && found.numbers.length === 0 && <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("No numbers found for this area code. Popular area codes can be sold out. Try a nearby one.")}</p>}
      {found && found.numbers.length > 0 && !choice && (
        <div className="breakdown" style={{ marginTop: 12 }}>
          {found.numbers.map((n) => (
            <div className="breakdown__row" key={n.number} style={{ alignItems: "center" }}>
              <span><strong>{n.number}</strong> <span className="table__sub">{[n.locality, n.region].filter(Boolean).join(", ")}</span></span>
              <button className="conn__btn" onClick={() => setChoice(n.number)}>{t("Choose")}</button>
            </div>
          ))}
        </div>
      )}

      {choice && (
        <div className="state" style={{ marginTop: 12, textAlign: "left" }} role="alertdialog" aria-label={t("Confirm purchase")}>
          <div className="state__title">{t("Buy {number}?", { number: choice })}</div>
          <div>
            {tx("Twilio will charge your account <b>{fee}</b> for this number, until you release it in Twilio.", { b: (s) => <strong>{s}</strong> },
              { fee: price != null ? t("${price} each month", { price: price.toFixed(2) }) : t("a monthly fee") })}
            {hasNumber && <> {t("This clinic already has a number. A second number adds a second monthly charge.")}</>}
          </div>
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
            <button className="conn__btn" disabled={busy} onClick={() => setChoice(null)}>{t("Cancel")}</button>
            <button className="conn__btn conn__btn--primary" disabled={busy} onClick={buy}>{busy ? t("Buying…") : t("Buy number")}</button>
          </div>
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- WhatsApp */

export type WhatsAppStatus = { mode: "twilio" | "meta" | "mock"; number: string | null; managed_number: string | null; needs_admin: boolean; number_in_account: boolean | null; covered_by_sms: boolean; own_consent_only: boolean; webhook_url: string | null; messages_ready: number; messages_waiting: number };

/** A number an Avishkar admin set up, or a sender in Twilio. Owners who sign in with Meta use whatsapp-connect.tsx. */
export function WhatsAppNumberModal({ owner, onClose, onDone }: { owner: boolean; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const { data, error, loading } = useApi<WhatsAppStatus>("/whatsapp");
  return (
    <Modal title="WhatsApp" sub={t("Send approved messages on WhatsApp, next to texts and emails.")} onClose={onClose}>
      {loading && !data ? <div style={{ marginTop: 16 }}><Loading rows={2} height={60} /></div> : error ? <div className="form-error" role="alert">{error}</div>
        : data && <WhatsAppForm data={data} owner={owner} onClose={onClose} onDone={onDone} />}
      {!data && <div className="modal__actions"><button className="conn__btn" onClick={onClose}>{t("Close")}</button></div>}
    </Modal>
  );
}

/** The same words in both WhatsApp windows. */
export function WhatsAppConsent({ checked, disabled, ownOnly, onChange }: { checked: boolean; disabled: boolean; ownOnly: boolean; onChange: (on: boolean) => void }) {
  const { t } = useT();
  const waysToAgree = t("A patient agrees by sending START to your WhatsApp number, with a WhatsApp consent column in the file you import, or when your team records it under Permission on the patient.");
  if (ownOnly) return <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("In France each patient has to agree to WhatsApp itself. Consent to texts does not cover it.")} {waysToAgree}</p>;
  return (
    <>
      <label className="upload__consent"><input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
        <span>{t("Our patients who agreed to text messages also agreed to WhatsApp messages. I checked our consent form.")}</span></label>
      <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("Without this, WhatsApp is offered only for patients who agreed to WhatsApp itself. French numbers always need that.")} {waysToAgree}</p>
    </>
  );
}

export function WhatsAppReady({ data }: { data: Pick<WhatsAppStatus, "messages_ready" | "messages_waiting"> }) {
  const { t, tn } = useT();
  return (
    <>
      <div className="breakdown" style={{ marginTop: 12 }}>
        <div className="breakdown__row"><span className="breakdown__label">{t("Messages WhatsApp approved")}</span>
          <span className="breakdown__value">{data.messages_ready}{data.messages_waiting > 0 && ` · ${tn(data.messages_waiting, "{n} waiting for WhatsApp", "{n} waiting for WhatsApp")}`}</span></div>
      </div>
      {data.messages_ready === 0 && <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("No card offers WhatsApp yet. It appears once a message is approved by Avishkar and then by WhatsApp.")}</p>}
    </>
  );
}

function WhatsAppForm({ data, owner, onClose, onDone }: { data: WhatsAppStatus; owner: boolean; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const [number, setNumber] = useState(data.number ?? data.managed_number ?? "");
  const managed = data.managed_number !== null;  // an Avishkar admin set it up with Meta
  const [covered, setCovered] = useState(data.covered_by_sms);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const toast = useToast();
  const small = { fontSize: 13, color: "var(--av-text-muted)" } as const;

  const save = async (to: string | null) => {
    setBusy(true); setErr(null);
    try {
      await api("/whatsapp", { method: "PUT", body: JSON.stringify({ number: to, covered_by_sms: covered }) });
      toast(to ? t("WhatsApp saved.") : t("WhatsApp disconnected.")); onDone();
    } catch (e) { setErr(fail(e, t("Could not save"))); setBusy(false); }
  };
  const copy = async () => { try { await navigator.clipboard.writeText(data.webhook_url ?? ""); toast(t("Webhook URL copied.")); } catch { toast(t("Copy failed. Select the text instead.")); } };

  return (
    <form onSubmit={(e) => { e.preventDefault(); void save(number.trim()); }}>
      {data.mode === "mock" && <p style={small}>{t("WhatsApp is not turned on for this server, so messages are only logged. Ask your Avishkar administrator to turn it on.")}</p>}
      {data.needs_admin && <p style={{ fontSize: 13, color: "var(--badge-critical)" }} role="alert">{t("WhatsApp messages do not go out right now. Ask your Avishkar administrator to check the connection.")}</p>}
      {data.number_in_account === false && !managed && <p style={{ fontSize: 13, color: "var(--badge-critical)" }} role="alert">{t("{number} is not a WhatsApp sender in the Twilio account, so messages will fail.", { number: data.number ?? "" })}</p>}
      {data.number && <WhatsAppReady data={data} />}

      <label className="field">{t("WhatsApp number of the clinic")}
        <input className="input" type="tel" placeholder="+33612345678" value={number} disabled={!owner || busy} readOnly={managed} onChange={(e) => setNumber(e.target.value)} required />
        <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
          {managed ? t("Set up by Avishkar. Ask your Avishkar administrator to change it.") : t("It must be registered as a WhatsApp sender in the Twilio account first. Use the international format.")}</span>
      </label>
      <WhatsAppConsent checked={covered} disabled={!owner || busy} ownOnly={data.own_consent_only} onChange={setCovered} />

      {owner && data.number && !managed && (
        <div style={{ marginTop: 12 }}>
          <div style={{ fontSize: 13, fontWeight: 600 }}>{t("Replies from patients")}</div>
          {data.webhook_url ? <>
            <p style={{ ...small, margin: "4px 0 8px" }}>{t("Set this address for incoming messages on the WhatsApp sender in Twilio. Without it you do not see replies, and STOP does not work.")}</p>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" readOnly value={data.webhook_url} onFocus={(e) => e.target.select()} style={{ flex: 1, fontSize: 12 }} aria-label={t("Webhook URL")} />
              <button type="button" className="conn__btn" onClick={copy}>{t("Copy")}</button>
            </div>
          </> : <p style={{ ...small, margin: "4px 0 8px" }}>{t("This server has no public address, so replies and STOP cannot arrive here.")}</p>}
        </div>
      )}

      <details style={{ marginTop: 12 }}>
        <summary style={{ cursor: "pointer", fontSize: 13 }}>{t("What WhatsApp allows")}</summary>
        <ul style={{ ...small, paddingLeft: 18, margin: "8px 0 0", display: "grid", gap: 4 }}>
          <li>{t("The first message must be worded exactly as WhatsApp approved it. Staff can choose another message, but not change the words.")}</li>
          <li>{t("For 24 hours after a patient writes, your team can answer in their own words.")}</li>
          <li>{t("WhatsApp does not deliver these messages to US numbers, so we do not offer it for them. Canada and other countries work.")}</li>
          <li>{t("US clinics: check with Avishkar that WhatsApp is covered by your HIPAA agreement before you use it.")}</li>
        </ul>
      </details>
      {!owner && <p style={small}>{t("Only the account owner can change connections.")}</p>}
      {err && <div className="form-error" role="alert">{err}</div>}
      <div className="modal__actions">
        {owner && data.number && <button type="button" className="conn__btn" disabled={busy}
          onClick={() => { if (confirm(t("Disconnect WhatsApp? Cards no longer offer it, and WhatsApp messages that are approved but not sent yet are stopped."))) void save(null); }}>{t("Disconnect")}</button>}
        <button type="button" className="conn__btn" onClick={onClose}>{owner ? t("Cancel") : t("Close")}</button>
        {owner && <button className="conn__btn conn__btn--primary" disabled={busy || !number.trim() || (number.trim() === data.number && covered === data.covered_by_sms)}>
          {busy ? t("Saving…") : data.number ? t("Save") : t("Connect")}</button>}
      </div>
    </form>
  );
}

/* ---------------------------------------------------------------- Email (SendGrid) */

type EmailStatus = {
  mode: "sendgrid" | "mock"; from_name: string; from_email: string; postal_address: string;
  from_check: { ok: boolean | null; reason: string }; ready: boolean; domains: { domain: string; valid: boolean }[] | null;
};

export function EmailModal({ owner, onClose, onDone }: { owner: boolean; onClose: () => void; onDone: () => void }) {
  const { t, ts } = useT();
  const eu = useRegion() === "eu";
  const { data, error, loading } = useApi<EmailStatus>("/email");
  const [f, setF] = useState<{ from_name: string; from_email: string; postal_address: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const toast = useToast();
  const form = f ?? (data ? { from_name: data.from_name, from_email: data.from_email, postal_address: data.postal_address } : null);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form) return;
    setBusy(true); setErr(null);
    try { await api("/email", { method: "PUT", body: JSON.stringify(form) }); toast(t("Email sender saved.")); onDone(); }
    catch (x) { setErr(fail(x, t("Could not save"))); setBusy(false); }
  };
  const test = async () => {
    setTesting(true); setErr(null);
    try { const r = await post<{ sent_to: string; provider: string }>("/email/test"); toast(r.provider === "mock" ? t("Test mode: no email was sent.") : t("Test email sent to {to}.", { to: r.sent_to })); }
    catch (x) { setErr(fail(x, t("Could not send the test email"))); }
    setTesting(false);
  };

  return (
    <Modal title={t("Email sender")} sub={t("Patients see this name and address on every email.")} onClose={onClose}>
      {loading && !data ? <div style={{ marginTop: 16 }}><Loading rows={1} height={80} /></div> : error ? <div className="form-error" role="alert">{error}</div> : data && form && (
        <form onSubmit={save}>
          {data.mode === "mock" && (
            <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("SendGrid is not turned on for this server, so emails are only logged. You can still set the sender now.")}</p>
          )}
          <label className="field">{t("From name")}
            <input className="input" disabled={!owner} value={form.from_name} maxLength={100} required onChange={(e) => setF({ ...form, from_name: e.target.value })} />
          </label>
          <label className="field">{t("From email")}
            <input className="input" type="email" disabled={!owner} value={form.from_email} required onChange={(e) => setF({ ...form, from_email: e.target.value })} />
            <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4, color: data.from_check.ok === false ? "var(--badge-critical)" : undefined }}>
              {ts(data.from_check.reason)} {t("It must be on a domain you verified in SendGrid.")}
            </span>
          </label>
          <label className="field">{t("Postal address")}
            <textarea className="input" rows={2} disabled={!owner} value={form.postal_address} minLength={10} maxLength={300} required
              placeholder="123 Main St, Scottsdale, AZ 85251" onChange={(e) => setF({ ...form, postal_address: e.target.value })} />
            <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
              {eu ? t("French law requires your clinic's identity and postal address in every marketing email. Emails are blocked until you add it.") : t("US law (CAN-SPAM) requires your postal address in every marketing email. Emails are blocked until you add it.")}
            </span>
          </label>
          {data.domains && data.domains.length > 0 && (
            <p className="table__sub" style={{ marginTop: 12 }}>{t("Verified in SendGrid: {domains}", { domains: data.domains.filter((d) => d.valid).map((d) => d.domain).join(", ") || t("none") })}</p>
          )}
          {err && <div className="form-error" role="alert">{err}</div>}
          <div className="modal__actions">
            <button type="button" className="conn__btn" onClick={onClose}>{t("Close")}</button>
            {owner && <button type="button" className="conn__btn" disabled={testing} onClick={test}>{testing ? t("Sending…") : t("Send test email to me")}</button>}
            {owner && <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? t("Saving…") : t("Save")}</button>}
          </div>
        </form>
      )}
      {!data && (
        <div className="modal__actions"><button className="conn__btn" onClick={onClose}>{t("Close")}</button></div>
      )}
    </Modal>
  );
}
