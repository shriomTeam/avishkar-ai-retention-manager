"use client";
import { useEffect, useState } from "react";
import { ago, api, post, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Crumb, ErrorState, Loading, Modal } from "@/components/ui";
import { EmailModal, SmsModal } from "@/components/channel-modals";
import { useMe } from "@/components/me";

type SyncStats = { guests?: number; appointments?: number; packages?: number; sales?: number; staff?: number; services?: number; inventory?: number; warnings?: string[] };
type SyncInfo = { state: "never" | "running" | "ok" | "error"; started_at: string | null; last_synced_at: string | null; error: string | null; stats: SyncStats; last_webhook_at: string | null };
type Pms = {
  key: string; name: string; logo: string; built_pipes: string[]; csv_entities: string[];
  connected: boolean; supported: boolean; status_label: string; connection_id: string | null; healthy: boolean; last_synced_at: string | null;
  sync: SyncInfo | null; webhook_url: string | null; webhook_signed: boolean;
};
const ENTITY_LABEL: Record<string, string> = { client: "Clients", appointment: "Appointments", sale: "Sales / invoices" };

/** One short line about syncing, for the card and the dialog. */
function syncLine(c: Pms): string {
  const s = c.sync;
  if (!c.connected || !s) return c.status_label;
  if (s.state === "running") return `Syncing now… started ${ago(s.started_at)}`;
  if (s.state === "error") return `Sync failed · ${s.error ?? "unknown error"}`;
  if (s.state === "never") return "Connected · first sync pending";
  return `Connected · last sync ${ago(s.last_synced_at)}`;
}
type Simple = { key: string; name: string; logo?: string; healthy: boolean; status_label: string };
type Data = { pms: Pms[]; channels: Simple[]; compliance: Simple[] };

export default function ConnectionsPage() {
  const { data, error, loading, reload } = useApi<Data>("/connections");
  const [modal, setModal] = useState<Pms | null>(null);
  const [channel, setChannel] = useState<"sms" | "email" | null>(null);
  const [csvFor, setCsvFor] = useState<Pms | null>(null);
  const toast = useToast();
  const me = useMe();
  const isOwner = me?.user.role === "owner";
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
    <section className="page page--active">
      <Crumb items={["Workspace", "System", "Connections"]} />
      <h1 className="h1">Connections</h1>
      <div className="sub">Avishkar plugs into whatever PMS you already use. Pick one or more — we sync patient data continuously.</div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={6} height={76} /> : data && (
        <>
          <h2 className="h2">Practice management systems</h2>
          <div className="conns">
            {data.pms.map((c) => (
              <div className="conn" key={c.key}>
                <div className="conn__logo">{c.logo}</div>
                <div className="conn__body">
                  <div className="conn__name">{c.name}</div>
                  <div className={`conn__status${c.connected ? (c.healthy ? " conn__status--on" : " conn__status--err") : c.key === "csv" ? " conn__status--on" : ""}`} aria-live="polite">
                    {c.connected || c.key === "csv" ? "● " : ""}{syncLine(c)}
                  </div>
                </div>
                <button className={`conn__btn${c.connected || !c.supported ? "" : " conn__btn--primary"}`}
                  onClick={() => c.key === "csv" ? (isOwner ? setCsvFor(c) : toast("Only the account owner can import files.")) : c.supported ? setModal(c) : toast(`${c.name} is coming soon. Ask us to prioritise it.`)}>
                  {c.key === "csv" ? "Upload" : c.connected ? "Configure" : "Connect"}
                </button>
              </div>
            ))}
          </div>

          <h2 className="h2">Outreach channels</h2>
          <SimpleList rows={data.channels} on={(r) => {
            if (r.key === "sms" || r.key === "email") setChannel(r.key);
            else if (r.key === "whatsapp") toast("WhatsApp is coming soon.");
            else toast("Phone call tasks are on for every clinic. More settings come later.");
          }} />
          <h2 className="h2">Compliance</h2>
          <SimpleList rows={data.compliance} on={(r) => toast(`${r.name}: ${r.status_label}`)} btn="View" check />
        </>
      )}

      {channel === "sms" && <SmsModal owner={!!isOwner} onClose={() => setChannel(null)} onDone={() => { setChannel(null); void reload(); }} />}
      {channel === "email" && <EmailModal owner={!!isOwner} onClose={() => setChannel(null)} onDone={() => { setChannel(null); void reload(); }} />}
      {csvFor && <Modal title="Upload a CSV export" sub="Clients first, then appointments and sales. Rows are matched by client ID, email or phone." onClose={() => setCsvFor(null)}>
        <CsvUpload provider={csvFor.key} entities={csvFor.csv_entities} onDone={() => void reload()} />
        <div className="modal__actions"><button className="conn__btn" onClick={() => setCsvFor(null)}>Close</button></div>
      </Modal>}
      {modal && <PmsModal pms={modal} owner={!!isOwner} onClose={() => setModal(null)} onDone={(sync) => { setModal(null); if (sync) setPollUntil(Date.now() + 90000); void reload(); }} />}
    </section>
  );
}

function SimpleList({ rows, on, btn = "Configure", check }: { rows: Simple[]; on: (r: Simple) => void; btn?: string; check?: boolean }) {
  return (
    <div className="conns">
      {rows.map((r) => (
        <div className="conn" key={r.key}>
          <div className="conn__logo">{check ? "✓" : r.logo}</div>
          <div className="conn__body">
            <div className="conn__name">{r.name}</div>
            <div className={`conn__status${r.healthy ? " conn__status--on" : ""}`}>{r.healthy ? "● " : ""}{r.status_label}</div>
          </div>
          <button className={`conn__btn${!r.healthy && !check && r.key === "whatsapp" ? " conn__btn--primary" : ""}`} onClick={() => on(r)}>
            {r.key === "whatsapp" ? "Connect" : btn}
          </button>
        </div>
      ))}
    </div>
  );
}

function PmsModal({ pms, owner, onClose, onDone }: { pms: Pms; owner: boolean; onClose: () => void; onDone: (sync?: boolean) => void }) {
  const [apiKey, setApiKey] = useState("");
  const [center, setCenter] = useState("");
  const [centers, setCenters] = useState<{ id: string; name: string }[] | null>(null);
  const findCenters = async () => {
    setErr(null);
    try {
      const r = await post<{ centers: { id: string; name: string }[] }>("/connections/zenoti/centers", { api_key: apiKey });
      setCenters(r.centers);
      if (r.centers.length === 1) setCenter(r.centers[0].id);
    } catch (x) { setErr(x instanceof Error ? x.message : "Could not check the key"); }
  };
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const toast = useToast();

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    try { await post("/connections/zenoti", { api_key: apiKey, center_id: center }); toast("Zenoti connected. The first sync can take a while."); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : "Could not connect"); setBusy(false); }
  };
  const sync = async () => {
    try { await post(`/sync/${pms.connection_id}`); toast("Sync started."); onDone(true); }
    catch (x) { setErr(x instanceof Error ? x.message : "Could not start sync"); }
  };
  const disconnect = async () => {
    if (!confirm(`Disconnect ${pms.name}? Syncing stops and the stored API key is deleted. Patient history stays.`)) return;
    try { await api(`/connections/${pms.connection_id}`, { method: "DELETE" }); toast(`${pms.name} disconnected.`); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : "Could not disconnect"); }
  };

  if (!owner) {
    return <Modal title={pms.name} sub="Only the account owner can change connections." onClose={onClose}><div className="modal__actions"><button className="conn__btn" onClick={onClose}>Close</button></div></Modal>;
  }
  if (pms.connected) {
    return (
      <Modal title={pms.name} sub={syncLine(pms)} onClose={onClose}>
        <div className="breakdown" style={{ marginTop: 12 }}>
          <div className="breakdown__row"><span className="breakdown__label">Last finished sync</span><span className="breakdown__value">{pms.last_synced_at ? new Date(pms.last_synced_at).toLocaleString() : "never"}</span></div>
          {pms.sync?.stats?.guests !== undefined && (
            <div className="breakdown__row"><span className="breakdown__label">Patients · appointments · packages</span><span className="breakdown__value">{pms.sync.stats.guests} · {pms.sync.stats.appointments} · {pms.sync.stats.packages}</span></div>
          )}
          {pms.sync?.stats?.sales !== undefined && (
            <div className="breakdown__row"><span className="breakdown__label">Sales · staff · services · products</span><span className="breakdown__value">{pms.sync.stats.sales} · {pms.sync.stats.staff ?? 0} · {pms.sync.stats.services ?? 0} · {pms.sync.stats.inventory ?? 0}</span></div>
          )}
          {pms.built_pipes.includes("webhook") && (
            <div className="breakdown__row"><span className="breakdown__label">Last webhook event</span><span className="breakdown__value">{pms.sync?.last_webhook_at ? ago(pms.sync.last_webhook_at) : "none yet"}</span></div>
          )}
        </div>
        {pms.sync?.stats?.warnings?.length ? <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>Partly synced: {pms.sync.stats.warnings.join("; ")}</p> : null}
        {pms.webhook_url && <WebhookBox pms={pms} onChanged={() => onDone()} />}
        {pms.built_pipes.includes("csv") && (
          <details style={{ marginTop: 12 }}>
            <summary style={{ cursor: "pointer", fontSize: 13 }}>Import a {pms.name} CSV export (history backfill)</summary>
            <CsvUpload provider={pms.key} entities={pms.csv_entities} onDone={() => undefined} />
          </details>
        )}
        <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
          Data also syncs by itself every night. The first sync of a large clinic can take about 30 minutes.
        </p>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button className="conn__btn" onClick={disconnect}>Disconnect</button>
          <button className="conn__btn" onClick={onClose}>Close</button>
          <button className="conn__btn conn__btn--primary" onClick={sync} disabled={pms.sync?.state === "running"}>
            {pms.sync?.state === "running" ? "Syncing…" : "Sync now"}</button>
        </div>
      </Modal>
    );
  }
  return (
    <Modal title={`Connect ${pms.name}`} sub="Create an API key in Zenoti under Admin > Setup > Apps. Read-only access is enough. After connecting, you get a webhook URL for real-time updates." onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">API key<input className="input" type="password" autoComplete="off" value={apiKey} onChange={(e) => setApiKey(e.target.value)} required minLength={8} /></label>
        {centers && centers.length > 0 ? (
          <label className="field">Center<select className="input" value={center} onChange={(e) => setCenter(e.target.value)} required>
            <option value="">Choose a center…</option>
            {centers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select></label>
        ) : (
          <label className="field">Center ID<input className="input" value={center} onChange={(e) => setCenter(e.target.value)} required minLength={8} placeholder="a3614939-…" /></label>
        )}
        {!centers && <button type="button" className="conn__btn" style={{ marginTop: 8 }} disabled={apiKey.length < 8} onClick={findCenters}>Find my centers</button>}
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>Cancel</button>
          <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? "Checking…" : "Connect"}</button>
        </div>
      </form>
    </Modal>
  );
}


function WebhookBox({ pms, onChanged }: { pms: Pms; onChanged: () => void }) {
  const [url, setUrl] = useState(pms.webhook_url ?? "");
  const [secret, setSecret] = useState("");
  const [header, setHeader] = useState("");
  const toast = useToast();
  const copy = async () => { try { await navigator.clipboard.writeText(url); toast("Webhook URL copied."); } catch { toast("Copy failed. Select the text instead."); } };
  const rotate = async () => {
    if (!confirm("Make a new webhook URL? The old one stops working at once; update it in your platform's webhook settings.")) return;
    const r = await post<{ webhook_url: string }>(`/connections/${pms.connection_id}/webhook/rotate`);
    setUrl(r.webhook_url); toast("New webhook URL made.");
  };
  const saveSecret = async (e: React.FormEvent) => {
    e.preventDefault();
    await api(`/connections/${pms.connection_id}/webhook`, { method: "PUT", body: JSON.stringify({ signing_secret: secret || null, signature_header: header || null }) });
    toast(secret ? "Signature check turned on." : "Signature check turned off."); setSecret(""); onChanged();
  };
  return (
    <div style={{ marginTop: 12 }}>
      <div style={{ fontSize: 13, fontWeight: 600 }}>Real-time updates (webhooks)</div>
      <p style={{ fontSize: 13, color: "var(--av-text-muted)", margin: "4px 0 8px" }}>
        In {pms.name}, add a webhook for guest, appointment and invoice events, and paste this URL. Keep it private: it works like a password.
      </p>
      <div style={{ display: "flex", gap: 8 }}>
        <input className="input" readOnly value={url} onFocus={(e) => e.target.select()} style={{ flex: 1, fontSize: 12 }} aria-label="Webhook URL" />
        <button type="button" className="conn__btn" onClick={copy}>Copy</button>
        <button type="button" className="conn__btn" onClick={rotate}>New URL</button>
      </div>
      <details style={{ marginTop: 8 }}>
        <summary style={{ cursor: "pointer", fontSize: 13 }}>Signature check {pms.webhook_signed ? "(on)" : "(optional)"}</summary>
        <form onSubmit={saveSecret}>
          <label className="field">Signing secret<input className="input" type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} placeholder="Leave empty to turn off" /></label>
          <label className="field">Signature header<input className="input" value={header} onChange={(e) => setHeader(e.target.value)} placeholder="e.g. X-Signature" /></label>
          <div className="modal__actions"><button className="conn__btn">Save</button></div>
        </form>
      </details>
    </div>
  );
}

function CsvUpload({ provider, entities, onDone }: { provider: string; entities: string[]; onDone: () => void }) {
  const [entity, setEntity] = useState(entities[0] ?? "client");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [result, setResult] = useState<{ stats: Record<string, number>; skipped: string[] } | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setBusy(true); setErr(null); setResult(null);
    const fd = new FormData();
    fd.append("entity", entity); fd.append("file", file);
    try { setResult(await api(`/connections/csv/${provider}`, { method: "POST", body: fd })); onDone(); }
    catch (x) { setErr(x instanceof Error ? x.message : "Upload failed"); }
    finally { setBusy(false); }
  };
  return (
    <form onSubmit={submit}>
      <label className="field">What is in the file<select className="input" value={entity} onChange={(e) => setEntity(e.target.value)}>
        {entities.map((x) => <option key={x} value={x}>{ENTITY_LABEL[x] ?? x}</option>)}
      </select></label>
      <label className="field">CSV file<input className="input" type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} required /></label>
      {err && <div className="form-error" role="alert">{err}</div>}
      {result && (
        <div style={{ fontSize: 13, marginTop: 10 }} aria-live="polite">
          Imported: {Object.entries(result.stats).filter(([k, v]) => k !== "skipped" && v).map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`).join(", ") || "nothing"}
          {result.stats.skipped ? ` · ${result.stats.skipped} rows skipped` : ""}
          {result.skipped.length > 0 && <ul style={{ margin: "6px 0 0", paddingLeft: 18, color: "var(--av-text-muted)" }}>{result.skipped.map((s) => <li key={s}>{s}</li>)}</ul>}
        </div>
      )}
      <div className="modal__actions"><button className="conn__btn conn__btn--primary" disabled={busy || !file}>{busy ? "Importing…" : "Import"}</button></div>
    </form>
  );
}
