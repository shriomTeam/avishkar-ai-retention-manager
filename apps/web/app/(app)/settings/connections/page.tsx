"use client";
import { useEffect, useState } from "react";
import { ago, api, post, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { ErrorState, Loading, Modal, SectionHead } from "@/components/ui";
import { EmailModal, SmsModal, WhatsAppNumberModal } from "@/components/channel-modals";
import { WhatsAppModal } from "@/components/whatsapp-connect";
import { useCan, useMe } from "@/components/me";
import { T, currentLang, locale, tr, useT } from "@/lib/i18n";
import { serverText } from "@/lib/servertext";
import { CsvUpload, UPLOAD_HELP } from "@/components/client-file-upload";

type SyncStats = { guests?: number; appointments?: number; packages?: number; sales?: number; staff?: number; services?: number; inventory?: number; warnings?: string[] };
type SyncInfo = { state: "never" | "running" | "ok" | "error"; started_at: string | null; last_synced_at: string | null; error: string | null; stats: SyncStats; last_webhook_at: string | null };
type Pms = {
  key: string; name: string; logo: string; built_pipes: string[]; csv_entities: string[];
  connected: boolean; supported: boolean; status_label: string; connection_id: string | null; healthy: boolean; last_synced_at: string | null;
  sync: SyncInfo | null; webhook_url: string | null; webhook_signed: boolean;
};
/** Status lines the API writes in English. */
const statusLabel = (s: string) => serverText(currentLang(), s);

/** One short line about syncing, for the card and the dialog. */
function syncLine(c: Pms): string {
  const s = c.sync;
  if (!c.connected || !s) return statusLabel(c.status_label);
  if (s.state === "running") return tr("Syncing now… started {when}", { when: ago(s.started_at) });
  if (s.state === "error") return tr("Sync failed · {why}", { why: s.error ?? tr("unknown error") });
  if (s.state === "never") return tr("Connected · first sync pending");
  return tr("Connected · last sync {when}", { when: ago(s.last_synced_at) });
}
type Simple = { key: string; name: string; logo?: string; healthy: boolean; status_label: string; connected?: boolean; state?: string; reconnect_by?: string | null; setup?: "connect" | "number" | null };
type Data = { pms: Pms[]; channels: Simple[]; compliance: Simple[] };

export default function ConnectionsPage() {
  const { t, ts } = useT();
  const { data, error, loading, reload } = useApi<Data>("/connections");
  const [modal, setModal] = useState<Pms | null>(null);
  const [channel, setChannel] = useState<"sms" | "email" | "whatsapp" | "whatsapp_number" | null>(null);
  const [csvFor, setCsvFor] = useState<Pms | null>(null);
  const toast = useToast();
  const me = useMe();
  const can = useCan();
  const isOwner = can("connections.manage");
  const running = data?.pms.some((c) => c.sync?.state === "running") ?? false;

  // After "Sync now", and while a sync runs, refresh every 3 seconds so the owner sees when it ends.
  const [pollUntil, setPollUntil] = useState(0);
  useEffect(() => {
    if (!running && pollUntil === 0) return;
    const t = setInterval(() => {
      void reload();
      if (!running && Date.now() > pollUntil) setPollUntil(0);
    }, 3000);
    return () => clearInterval(t);
  }, [running, pollUntil, reload]);

  return (
    <>
      <SectionHead title={t("Connections")}
        sub={t("Your booking system, and the text, WhatsApp and email channels Avishkar sends through. Patient data syncs continuously.")} />

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={6} height={76} /> : data && (
        <>
          <h3 className="h3">{t("Practice management systems")}</h3>
          <div className="conns">
            {data.pms.map((c) => (
              <div className="conn" key={c.key}>
                <div className="conn__logo">{c.logo}</div>
                <div className="conn__body">
                  <div className="conn__name">{ts(c.name)}</div>
                  <div className={`conn__status${c.connected ? (c.healthy ? " conn__status--on" : " conn__status--err") : c.key === "csv" ? " conn__status--on" : ""}`} aria-live="polite">
                    {c.connected || c.key === "csv" ? "● " : ""}{syncLine(c)}
                  </div>
                </div>
                <button className={`conn__btn${c.connected || !c.supported ? "" : " conn__btn--primary"}`}
                  onClick={() => c.key === "csv" ? (can("data.import") ? setCsvFor(c) : toast(t("Your role cannot import files."))) : c.supported ? setModal(c) : toast(t("{name} is coming soon. Ask us to prioritise it.", { name: c.name }))}>
                  {c.key === "csv" ? t("Upload") : c.connected ? t("Configure") : t("Connect")}
                </button>
              </div>
            ))}
          </div>

          <h3 className="h3">{t("Outreach channels")}</h3>
          <SimpleList rows={data.channels} on={(r) => {
            if (r.key === "sms" || r.key === "email") setChannel(r.key);
            else if (r.key === "whatsapp") r.setup ? setChannel(r.setup === "connect" ? "whatsapp" : "whatsapp_number") : toast(t("WhatsApp is not available yet."));
            else toast(t("Phone call tasks are on for every clinic. More settings come later."));
          }} />
          <h3 className="h3">{t("Compliance")}</h3>
          <SimpleList rows={data.compliance} on={(r) => toast(`${ts(r.name)}: ${statusLabel(r.status_label)}`)} btn="View" check />
        </>
      )}

      {channel === "sms" && <SmsModal owner={!!isOwner} onClose={() => setChannel(null)} onDone={() => { setChannel(null); void reload(); }} />}
      {channel === "whatsapp" && <WhatsAppModal owner={!!can("team.manage")} canEdit={!!isOwner} onClose={() => setChannel(null)} onDone={() => void reload()} />}
      {channel === "email" && <EmailModal owner={!!isOwner} onClose={() => setChannel(null)} onDone={() => { setChannel(null); void reload(); }} />}
      {channel === "whatsapp_number" && <WhatsAppNumberModal owner={!!isOwner} onClose={() => setChannel(null)} onDone={() => { setChannel(null); void reload(); }} />}
      {csvFor && <Modal title={t("Upload a CSV or Excel export")} sub={t(UPLOAD_HELP)} onClose={() => setCsvFor(null)}>
        <CsvUpload provider={csvFor.key} entities={csvFor.csv_entities} onDone={() => void reload()} onClose={() => setCsvFor(null)} />
      </Modal>}
      {modal && <PmsModal pms={modal} owner={!!isOwner} onClose={() => setModal(null)} onDone={(sync) => { setModal(null); if (sync) setPollUntil(Date.now() + 90000); void reload(); }} />}
    </>
  );
}

/** The WhatsApp row. With Connect WhatsApp the API sends the state of the connection as a code, not a sentence. */
function waLabel(r: Simple, t: (s: string, v?: Record<string, string | number>) => string): string {
  if (r.reconnect_by) return t("Reconnect before {date}", { date: new Date(r.reconnect_by).toLocaleDateString(locale(), { day: "numeric", month: "long" }) });
  if (r.setup === "number" || r.state === "connected") return statusLabel(r.status_label);
  switch (r.state) {
    case "connecting": return t("Connecting…");
    case "needs_attention": return t("Needs attention");
    case "needs_reconnect": return t("Needs reconnect");
    case "not_connected": return t("Not connected");
    default: return t("WhatsApp is not available yet.");
  }
}

function waButton(r: Simple, t: (s: string) => string): string {
  if (r.setup === "number") return r.connected ? t("Configure") : t("Connect");
  return r.state === "connected" && !r.reconnect_by ? t("Configure") : r.state === "needs_reconnect" || r.reconnect_by ? t("Reconnect") : r.state === "needs_attention" ? t("Fix") : t("Connect");
}

function SimpleList({ rows, on, btn = "Configure", check }: { rows: Simple[]; on: (r: Simple) => void; btn?: string; check?: boolean }) {
  const { t, ts } = useT();
  return (
    <div className="conns">
      {rows.map((r) => (
        <div className="conn" key={r.key}>
          <div className="conn__logo">{check ? "✓" : r.logo}</div>
          <div className="conn__body">
            <div className="conn__name">{ts(r.name)}</div>
            <div className={`conn__status${r.healthy ? " conn__status--on" : r.state === "needs_attention" || r.state === "needs_reconnect" || r.reconnect_by ? " conn__status--err" : ""}`} aria-live="polite">{r.healthy ? "● " : ""}{r.key === "whatsapp" ? waLabel(r, t) : statusLabel(r.status_label)}</div>
          </div>
          <button className={`conn__btn${r.connected === false && (r.setup === "number" || r.state === "not_connected") ? " conn__btn--primary" : ""}`} onClick={() => on(r)}>
            {r.key === "whatsapp" ? waButton(r, t) : t(btn)}
          </button>
        </div>
      ))}
    </div>
  );
}

function PmsModal({ pms, owner, onClose, onDone }: { pms: Pms; owner: boolean; onClose: () => void; onDone: (sync?: boolean) => void }) {
  const { t } = useT();
  const [apiKey, setApiKey] = useState("");
  const [center, setCenter] = useState("");
  const [centers, setCenters] = useState<{ id: string; name: string }[] | null>(null);
  const findCenters = async () => {
    setErr(null);
    try {
      const r = await post<{ centers: { id: string; name: string }[] }>("/connections/zenoti/centers", { api_key: apiKey });
      setCenters(r.centers);
      if (r.centers.length === 1) setCenter(r.centers[0].id);
    } catch (x) { setErr(x instanceof Error ? x.message : t("Could not check the key")); }
  };
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { await post("/connections/zenoti", { api_key: apiKey, center_id: center }); toast(t("Zenoti connected. The first sync can take a while.")); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : t("Could not connect")); setBusy(false); }
  };
  const sync = async () => {
    try { await post(`/sync/${pms.connection_id}`); toast(t("Sync started.")); onDone(true); }
    catch (x) { setErr(x instanceof Error ? x.message : t("Could not start sync")); }
  };
  const disconnect = async () => {
    if (!confirm(t("Disconnect {name}? Syncing stops and the stored API key is deleted. Patient history stays.", { name: pms.name }))) return;
    try { await api(`/connections/${pms.connection_id}`, { method: "DELETE" }); toast(t("{name} disconnected.", { name: pms.name })); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : t("Could not disconnect")); }
  };

  if (!owner) {
    return <Modal title={pms.name} sub={t("Only the account owner can change connections.")} onClose={onClose}><div className="modal__actions"><button className="conn__btn" onClick={onClose}>{t("Close")}</button></div></Modal>;
  }
  if (pms.connected) {
    return (
      <Modal title={pms.name} sub={syncLine(pms)} onClose={onClose}>
        <div className="breakdown" style={{ marginTop: 12 }}>
          <div className="breakdown__row"><span className="breakdown__label">{t("Last finished sync")}</span><span className="breakdown__value">{pms.last_synced_at ? new Date(pms.last_synced_at).toLocaleString(locale()) : t("never")}</span></div>
          {pms.sync?.stats?.guests !== undefined && (
            <div className="breakdown__row"><span className="breakdown__label">{t("Patients · appointments · packages")}</span><span className="breakdown__value">{pms.sync.stats.guests} · {pms.sync.stats.appointments} · {pms.sync.stats.packages}</span></div>
          )}
          {pms.sync?.stats?.sales !== undefined && (
            <div className="breakdown__row"><span className="breakdown__label">{t("Sales · staff · services · products")}</span><span className="breakdown__value">{pms.sync.stats.sales} · {pms.sync.stats.staff ?? 0} · {pms.sync.stats.services ?? 0} · {pms.sync.stats.inventory ?? 0}</span></div>
          )}
          {pms.built_pipes.includes("webhook") && (
            <div className="breakdown__row"><span className="breakdown__label">{t("Last webhook event")}</span><span className="breakdown__value">{pms.sync?.last_webhook_at ? ago(pms.sync.last_webhook_at) : t("none yet")}</span></div>
          )}
        </div>
        {pms.sync?.stats?.warnings?.length ? <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("Partly synced: {what}", { what: pms.sync.stats.warnings.join("; ") })}</p> : null}
        {pms.webhook_url && <WebhookBox pms={pms} onChanged={() => onDone()} />}
        {pms.built_pipes.includes("csv") && (
          <details style={{ marginTop: 12 }}>
            <summary style={{ cursor: "pointer", fontSize: 13 }}>{t("Import a {name} CSV export (history backfill)", { name: pms.name })}</summary>
            <CsvUpload provider={pms.key} entities={pms.csv_entities} onDone={() => undefined} />
          </details>
        )}
        <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
          {t("Data also syncs by itself every night. The first sync of a large clinic can take about 30 minutes.")}
        </p>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button className="conn__btn" onClick={disconnect}>{t("Disconnect")}</button>
          <button className="conn__btn" onClick={onClose}>{t("Close")}</button>
          <button className="conn__btn conn__btn--primary" onClick={sync} disabled={pms.sync?.state === "running"}>
            {pms.sync?.state === "running" ? t("Syncing…") : t("Sync now")}</button>
        </div>
      </Modal>
    );
  }
  return (
    <Modal title={t("Connect {name}", { name: pms.name })} sub={t("Create an API key in Zenoti under Admin > Setup > Apps. Read-only access is enough. After connecting, you get a webhook URL for real-time updates.")} onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">{t("API key")}<input className="input" type="password" autoComplete="off" value={apiKey} onChange={(e) => setApiKey(e.target.value)} required minLength={8} /></label>
        {centers && centers.length > 0 ? (
          <label className="field">{t("Center")}<select className="input" value={center} onChange={(e) => setCenter(e.target.value)} required>
            <option value="">{t("Choose a center…")}</option>
            {centers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select></label>
        ) : (
          <label className="field">{t("Center ID")}<input className="input" value={center} onChange={(e) => setCenter(e.target.value)} required minLength={8} placeholder="a3614939-…" /></label>
        )}
        {!centers && <button type="button" className="conn__btn" style={{ marginTop: 8 }} disabled={apiKey.length < 8} onClick={findCenters}>{t("Find my centers")}</button>}
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>{t("Cancel")}</button>
          <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? t("Checking…") : t("Connect")}</button>
        </div>
      </form>
    </Modal>
  );
}


function WebhookBox({ pms, onChanged }: { pms: Pms; onChanged: () => void }) {
  const { t } = useT();
  const [url, setUrl] = useState(pms.webhook_url ?? "");
  const [secret, setSecret] = useState("");
  const [header, setHeader] = useState("");
  const toast = useToast();
  const copy = async () => { try { await navigator.clipboard.writeText(url); toast(t("Webhook URL copied.")); } catch { toast(t("Copy failed. Select the text instead.")); } };
  const rotate = async () => {
    if (!confirm(t("Make a new webhook URL? The old one stops working at once; update it in your platform's webhook settings."))) return;
    const r = await post<{ webhook_url: string }>(`/connections/${pms.connection_id}/webhook/rotate`);
    setUrl(r.webhook_url); toast(t("New webhook URL made."));
  };
  const saveSecret = async (e: React.FormEvent) => {
    e.preventDefault();
    await api(`/connections/${pms.connection_id}/webhook`, { method: "PUT", body: JSON.stringify({ signing_secret: secret || null, signature_header: header || null }) });
    toast(secret ? t("Signature check turned on.") : t("Signature check turned off.")); setSecret(""); onChanged();
  };
  return (
    <div style={{ marginTop: 12 }}>
      <div style={{ fontSize: 13, fontWeight: 600 }}>{t("Real-time updates (webhooks)")}</div>
      <p style={{ fontSize: 13, color: "var(--av-text-muted)", margin: "4px 0 8px" }}>
        {t("In {name}, add a webhook for guest, appointment and invoice events, and paste this URL. Keep it private: it works like a password.", { name: pms.name })}
      </p>
      <div style={{ display: "flex", gap: 8 }}>
        <input className="input" readOnly value={url} onFocus={(e) => e.target.select()} style={{ flex: 1, fontSize: 12 }} aria-label={t("Webhook URL")} />
        <button type="button" className="conn__btn" onClick={copy}>{t("Copy")}</button>
        <button type="button" className="conn__btn" onClick={rotate}>{t("New URL")}</button>
      </div>
      <details style={{ marginTop: 8 }}>
        <summary style={{ cursor: "pointer", fontSize: 13 }}>{t("Signature check")} {pms.webhook_signed ? t("(on)") : t("(optional)")}</summary>
        <form onSubmit={saveSecret}>
          <label className="field">{t("Signing secret")}<input className="input" type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} placeholder={t("Leave empty to turn off")} /></label>
          <label className="field">{t("Signature header")}<input className="input" value={header} onChange={(e) => setHeader(e.target.value)} placeholder={t("e.g. X-Signature")} /></label>
          <div className="modal__actions"><button className="conn__btn">{t("Save")}</button></div>
        </form>
      </details>
    </div>
  );
}
