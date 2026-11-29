"use client";
import { useState } from "react";
import { api, post, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Loading, Modal } from "@/components/ui";

const fail = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback);

/* ---------------------------------------------------------------- SMS (Twilio) */

type SmsStatus = { auto_reply: boolean; number_releasable: boolean | null; test_number: string | null; mode: "twilio" | "mock"; number: string | null; number_in_account: boolean | null; account: { status: string; type: string } | null; messaging_service: boolean };
type Pool = { numbers: { sid: string; number: string; label: string }[] };
type Found = { numbers: { number: string; locality: string | null; region: string | null }[]; monthly_price: number | null };

export function SmsModal({ owner, onClose, onDone }: { owner: boolean; onClose: () => void; onDone: () => void }) {
  const { data, error, loading } = useApi<SmsStatus>("/sms");
  const [tab, setTab] = useState<"use" | "buy">("use");
  const toast = useToast();
  const [err, setErr] = useState<string | null>(null);

  const done = (msg: string) => { toast(msg); onDone(); };

  return (
    <Modal title="SMS sending number" sub="Text messages to patients go out from this number." onClose={onClose}>
      {loading && !data ? <div style={{ marginTop: 16 }}><Loading rows={1} height={60} /></div> : error ? <div className="form-error" role="alert">{error}</div> : data && (
        <>
          <div className="breakdown" style={{ marginTop: 12 }}>
            <div className="breakdown__row"><span className="breakdown__label">Sending number</span>
              <span className="breakdown__value">{data.number ?? "None yet"}</span></div>
            <div className="breakdown__row"><span className="breakdown__label">Twilio</span>
              <span className="breakdown__value">{data.mode === "twilio" ? `On${data.account ? ` · ${data.account.type} account, ${data.account.status}` : ""}` : "Test mode"}</span></div>
          </div>

          {data.mode === "mock" && (
            <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
              Twilio is not turned on for this server, so messages are only logged. Ask your Avishkar administrator to turn it on.
            </p>
          )}
          {data.mode === "twilio" && data.number && data.number_in_account === false && (
            <p style={{ fontSize: 13, color: "var(--badge-critical)" }} role="alert">
              {data.number} is not in your Twilio account, so text messages will fail. Choose or buy another number below.
            </p>
          )}
          {data.mode === "twilio" && data.account?.type === "Trial" && (
            <p style={{ fontSize: 13, color: "var(--badge-high)" }}>This is a Twilio trial account. It can send only to numbers you verified in Twilio.</p>
          )}
          {data.mode === "twilio" && !owner && <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>Only an owner can change the number.</p>}

          <AutoReply on={data.auto_reply} owner={owner} onDone={done} setErr={setErr} />

          {owner && data.number && <TestText key={data.test_number ?? ""} saved={data.test_number} live={data.mode === "twilio"} setErr={setErr} />}

          {data.mode === "twilio" && owner && (
            <>
              <div className="chips" style={{ margin: "16px 0 8px" }}>
                <button className={`chip${tab === "use" ? " chip--active" : ""}`} onClick={() => { setTab("use"); setErr(null); }}>Use an existing number</button>
                <button className={`chip${tab === "buy" ? " chip--active" : ""}`} onClick={() => { setTab("buy"); setErr(null); }}>Buy a new number</button>
              </div>
              {tab === "use" ? <UseExisting current={data.number} onDone={done} setErr={setErr} /> : <BuyNew hasNumber={!!data.number} onDone={done} setErr={setErr} />}
              {tab === "use" && data.number && <ReleaseNumber number={data.number} releasable={data.number_releasable === true} onDone={done} setErr={setErr} />}
            </>
          )}
          {err && <div className="form-error" role="alert">{err}</div>}
        </>
      )}
      <div className="modal__actions"><button className="conn__btn" onClick={onClose}>Close</button></div>
    </Modal>
  );
}

function AutoReply({ on, owner, onDone, setErr }: { on: boolean; owner: boolean; onDone: (m: string) => void; setErr: (m: string | null) => void }) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const set = async (enabled: boolean) => {
    setBusy(true); setErr(null);
    try { await api("/sms/auto-reply", { method: "PUT", body: JSON.stringify({ enabled }) }); setConfirm(false); onDone(enabled ? "Auto-reply is on." : "Auto-reply is off."); }
    catch (e) { setErr(fail(e, "Could not change auto-reply")); }
    setBusy(false);
  };
  return (
    <div style={{ marginTop: 16 }}>
      <div className="table__sub" style={{ marginBottom: 6 }}>Replies from patients</div>
      <div role="radiogroup" aria-label="Auto-reply" style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
        <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 14 }}>
          <input type="radio" name="auto-reply" checked={!on} disabled={!owner || busy} onChange={() => { if (on) set(false); }} /> Auto-reply off
        </label>
        <label style={{ display: "flex", gap: 6, alignItems: "center", fontSize: 14 }}>
          <input type="radio" name="auto-reply" checked={on} disabled={!owner || busy} onChange={() => { if (!on) setConfirm(true); }} /> Auto-reply on
        </label>
      </div>
      <p className="table__sub" style={{ textTransform: "none", letterSpacing: 0, marginTop: 6 }}>
        {on
          ? "The AI answers simple booking questions at once, without your approval. Complaints, health, price and unclear messages always go to your team."
          : "The AI writes a draft reply. Your team approves it on the Today page before it is sent."}
        {!owner && " Only an owner can change this."}
      </p>
      {confirm && (
        <div className="state" style={{ marginTop: 12, textAlign: "left" }} role="alertdialog" aria-label="Confirm auto-reply">
          <div className="state__title">Turn on auto-reply?</div>
          <div>The AI will message patients without your approval. It never answers complaints, health questions or prices. It replies at most 3 times a day to one patient. STOP is always honored. Every auto-reply is in the Audit log.</div>
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
            <button className="conn__btn" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
            <button className="conn__btn conn__btn--primary" disabled={busy} onClick={() => set(true)}>{busy ? "Saving…" : "Turn on"}</button>
          </div>
        </div>
      )}
    </div>
  );
}

function TestText({ saved, live, setErr }: { saved: string | null; live: boolean; setErr: (m: string | null) => void }) {
  const [to, setTo] = useState(saved ?? "");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try {
      const r = await post<{ sent_to: string; provider: string }>("/sms/test", { to: to.trim() || null });
      toast(r.provider === "mock" ? "Test mode: no text was sent." : `Test text sent to ${r.sent_to}.`);
    } catch (x) { setErr(fail(x, "Could not send the test text")); }
    setBusy(false);
  };
  return (
    <form onSubmit={send} style={{ marginTop: 16 }}>
      <label className="field" style={{ margin: 0 }}>Send a test text to
        <div style={{ display: "flex", gap: 8 }}>
          <input className="input" type="tel" style={{ flex: 1 }} placeholder="+16025550123" value={to} onChange={(e) => setTo(e.target.value)} required={!saved} />
          <button className="conn__btn" style={{ height: 40 }} disabled={busy || (!to.trim() && !saved)}>{busy ? "Sending…" : "Send test"}</button>
        </div>
        <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
          {saved ? "The last number you used is filled in. " : ""}Use your own phone, in international format.{live ? "" : " Test mode: nothing is delivered."}
        </span>
      </label>
    </form>
  );
}

function UseExisting({ current, onDone, setErr }: { current: string | null; onDone: (m: string) => void; setErr: (m: string | null) => void }) {
  const { data, error, loading } = useApi<Pool>("/sms/numbers");
  const [busy, setBusy] = useState<string | null>(null);
  const use = async (sid: string) => {
    setBusy(sid); setErr(null);
    try { await post("/sms/use", { sid }); onDone("SMS number saved."); }
    catch (e) { setErr(fail(e, "Could not use this number")); setBusy(null); }
  };
  if (loading && !data) return <Loading rows={1} height={48} />;
  if (error) return <div className="form-error" role="alert">{error}</div>;
  if (!data || data.numbers.length === 0)
    return <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>No free numbers are ready for clinics. Buy a new number in the other tab.</p>;
  return (
    <div className="breakdown">
      {data.numbers.map((n) => (
        <div className="breakdown__row" key={n.sid} style={{ alignItems: "center" }}>
          <span><strong>{n.number}</strong> <span className="table__sub">{n.label}</span></span>
          <button className="conn__btn conn__btn--primary" disabled={busy !== null || n.number === current} onClick={() => use(n.sid)}>
            {n.number === current ? "In use" : busy === n.sid ? "Saving…" : "Use"}
          </button>
        </div>
      ))}
    </div>
  );
}

function ReleaseNumber({ number, releasable, onDone, setErr }: { number: string; releasable: boolean; onDone: (m: string) => void; setErr: (m: string | null) => void }) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const release = async () => {
    setBusy(true); setErr(null);
    try { await post("/sms/release", { confirm_release: true }); onDone(`Released ${number} to Twilio.`); }
    catch (e) { setErr(fail(e, "Could not release this number")); setBusy(false); }
  };
  return (
    <div style={{ marginTop: 12 }}>
      <div className="table__sub" style={{ marginBottom: 6 }}>Number in use by this clinic</div>
      <div className="breakdown">
        <div className="breakdown__row" style={{ alignItems: "center" }}>
          <span><strong>{number}</strong></span>
          {releasable
            ? <button className="conn__btn" disabled={busy || confirm} onClick={() => setConfirm(true)}>Release</button>
            : <span className="table__sub">Release it in Twilio</span>}
        </div>
      </div>
      {confirm && (
        <div className="state" style={{ marginTop: 12, textAlign: "left" }} role="alertdialog" aria-label="Confirm release">
          <div className="state__title">Release {number}?</div>
          <div>The number goes back to Twilio. You cannot get it back, and texts stop until you choose or buy another number. The monthly charge for it stops.</div>
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
            <button className="conn__btn" disabled={busy} onClick={() => setConfirm(false)}>Cancel</button>
            <button className="conn__btn conn__btn--primary" disabled={busy} onClick={release}>{busy ? "Releasing…" : "Release number"}</button>
          </div>
        </div>
      )}
    </div>
  );
}

function BuyNew({ hasNumber, onDone, setErr }: { hasNumber: boolean; onDone: (m: string) => void; setErr: (m: string | null) => void }) {
  const [area, setArea] = useState("");
  const [found, setFound] = useState<Found | null>(null);
  const [searching, setSearching] = useState(false);
  const [choice, setChoice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const search = async (e: React.FormEvent) => {
    e.preventDefault();
    setSearching(true); setErr(null); setChoice(null);
    try { setFound(await api<Found>(`/sms/available?area_code=${encodeURIComponent(area)}`)); }
    catch (x) { setErr(fail(x, "Search failed")); setFound(null); }
    setSearching(false);
  };
  const buy = async () => {
    if (!choice) return;
    setBusy(true); setErr(null);
    try { await post("/sms/buy", { phone_number: choice, confirm_monthly_charge: true, replace: hasNumber }); onDone(`Bought ${choice}. It is now your sending number.`); }
    catch (x) { setErr(fail(x, "Could not buy this number")); setBusy(false); }
  };

  const price = found?.monthly_price;
  return (
    <div>
      <form onSubmit={search} style={{ display: "flex", gap: 8, alignItems: "end" }}>
        <label className="field" style={{ margin: 0, flex: 1 }}>US area code
          <input className="input" inputMode="numeric" pattern="\d{3}" maxLength={3} placeholder="602" value={area} onChange={(e) => setArea(e.target.value.replace(/\D/g, ""))} required />
        </label>
        <button className="conn__btn conn__btn--primary" style={{ height: 40 }} disabled={searching || area.length !== 3}>{searching ? "Searching…" : "Search"}</button>
      </form>

      {found && found.numbers.length === 0 && <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>No numbers found for this area code. Popular area codes can be sold out. Try a nearby one.</p>}
      {found && found.numbers.length > 0 && !choice && (
        <div className="breakdown" style={{ marginTop: 12 }}>
          {found.numbers.map((n) => (
            <div className="breakdown__row" key={n.number} style={{ alignItems: "center" }}>
              <span><strong>{n.number}</strong> <span className="table__sub">{[n.locality, n.region].filter(Boolean).join(", ")}</span></span>
              <button className="conn__btn" onClick={() => setChoice(n.number)}>Choose</button>
            </div>
          ))}
        </div>
      )}

      {choice && (
        <div className="state" style={{ marginTop: 12, textAlign: "left" }} role="alertdialog" aria-label="Confirm purchase">
          <div className="state__title">Buy {choice}?</div>
          <div>
            Twilio will charge your account {price != null ? <strong>${price.toFixed(2)} each month</strong> : "a monthly fee"} for this number, until you release it in Twilio.
            {hasNumber && <> This clinic already has a number. A second number adds a second monthly charge.</>}
          </div>
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
            <button className="conn__btn" disabled={busy} onClick={() => setChoice(null)}>Cancel</button>
            <button className="conn__btn conn__btn--primary" disabled={busy} onClick={buy}>{busy ? "Buying…" : "Buy number"}</button>
          </div>
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- Email (SendGrid) */

type EmailStatus = {
  mode: "sendgrid" | "mock"; from_name: string; from_email: string; postal_address: string;
  from_check: { ok: boolean | null; reason: string }; ready: boolean; domains: { domain: string; valid: boolean }[] | null;
};

export function EmailModal({ owner, onClose, onDone }: { owner: boolean; onClose: () => void; onDone: () => void }) {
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
    try { await api("/email", { method: "PUT", body: JSON.stringify(form) }); toast("Email sender saved."); onDone(); }
    catch (x) { setErr(fail(x, "Could not save")); setBusy(false); }
  };
  const test = async () => {
    setTesting(true); setErr(null);
    try { const r = await post<{ sent_to: string; provider: string }>("/email/test"); toast(r.provider === "mock" ? "Test mode: no email was sent." : `Test email sent to ${r.sent_to}.`); }
    catch (x) { setErr(fail(x, "Could not send the test email")); }
    setTesting(false);
  };

  return (
    <Modal title="Email sender" sub="Patients see this name and address on every email." onClose={onClose}>
      {loading && !data ? <div style={{ marginTop: 16 }}><Loading rows={1} height={80} /></div> : error ? <div className="form-error" role="alert">{error}</div> : data && form && (
        <form onSubmit={save}>
          {data.mode === "mock" && (
            <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>SendGrid is not turned on for this server, so emails are only logged. You can still set the sender now.</p>
          )}
          <label className="field">From name
            <input className="input" disabled={!owner} value={form.from_name} maxLength={100} required onChange={(e) => setF({ ...form, from_name: e.target.value })} />
          </label>
          <label className="field">From email
            <input className="input" type="email" disabled={!owner} value={form.from_email} required onChange={(e) => setF({ ...form, from_email: e.target.value })} />
            <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4, color: data.from_check.ok === false ? "var(--badge-critical)" : undefined }}>
              {data.from_check.reason} It must be on a domain you verified in SendGrid.
            </span>
          </label>
          <label className="field">Postal address
            <textarea className="input" rows={2} disabled={!owner} value={form.postal_address} minLength={10} maxLength={300} required
              placeholder="123 Main St, Scottsdale, AZ 85251" onChange={(e) => setF({ ...form, postal_address: e.target.value })} />
            <span className="table__sub" style={{ textTransform: "none", letterSpacing: 0, display: "block", marginTop: 4 }}>
              US law (CAN-SPAM) requires your postal address in every marketing email. Emails are blocked until you add it.
            </span>
          </label>
          {data.domains && data.domains.length > 0 && (
            <p className="table__sub" style={{ marginTop: 12 }}>Verified in SendGrid: {data.domains.filter((d) => d.valid).map((d) => d.domain).join(", ") || "none"}</p>
          )}
          {err && <div className="form-error" role="alert">{err}</div>}
          <div className="modal__actions">
            <button type="button" className="conn__btn" onClick={onClose}>Close</button>
            {owner && <button type="button" className="conn__btn" disabled={testing} onClick={test}>{testing ? "Sending…" : "Send test email to me"}</button>}
            {owner && <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? "Saving…" : "Save"}</button>}
          </div>
        </form>
      )}
      {!data && (
        <div className="modal__actions"><button className="conn__btn" onClick={onClose}>Close</button></div>
      )}
    </Modal>
  );
}
