"use client";
import { useEffect, useState } from "react";
import { ago, api, post, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Crumb, ErrorState, Loading, Modal } from "@/components/ui";
import { EmailModal, SmsModal } from "@/components/channel-modals";
import { useMe } from "@/components/me";

type SyncInfo = { state: "never" | "running" | "ok" | "error"; started_at: string | null; last_synced_at: string | null; error: string | null; stats: { guests?: number; appointments?: number; packages?: number } };
type Pms = { key: string; name: string; logo: string; connected: boolean; supported: boolean; status_label: string; connection_id: string | null; healthy: boolean; last_synced_at: string | null; sync: SyncInfo | null };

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
                <button className={`conn__btn${c.connected ? "" : " conn__btn--primary"}`}
                  onClick={() => c.supported ? setModal(c) : toast(`${c.name} is coming soon.`)}>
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
        </div>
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
    <Modal title={`Connect ${pms.name}`} sub="Create an API key in Zenoti under Admin > Setup > Apps. Read-only access is enough." onClose={onClose}>
      <form onSubmit={submit}>
        <label className="field">API key<input className="input" type="password" autoComplete="off" value={apiKey} onChange={(e) => setApiKey(e.target.value)} required minLength={8} /></label>
        <label className="field">Center ID<input className="input" value={center} onChange={(e) => setCenter(e.target.value)} required minLength={8} placeholder="a3614939-…" /></label>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          <button type="button" className="conn__btn" onClick={onClose}>Cancel</button>
          <button className="conn__btn conn__btn--primary" disabled={busy}>{busy ? "Checking…" : "Connect"}</button>
        </div>
      </form>
    </Modal>
  );
}
