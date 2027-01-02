"use client";
import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { post, useApi, money } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Crumb, Empty, ErrorState, Loading, MenuChip, Metric } from "@/components/ui";
import { ClientFileModal } from "@/components/client-file-upload";
import { useT } from "@/lib/i18n";
import { PermissionLink } from "@/components/permission";
import { useCan } from "@/components/me";
import { CampaignWizard } from "@/components/bulk-email";

type Data = {
  metrics: { total: { value: number; text: string }; estimate: { value: number; model: "legacy" | "new"; low?: number; high?: number; rate?: number; text: string }; in_outreach: { value: number; text: string }; recovered: { value: number; text: string } };
  rows: { patient_id: string; name: string; sub: string; days: number | null; history: string; ltv: number; last_visit: string; in_outreach: boolean }[];
};
type Bucket = "all" | "60-120" | "120-180" | "180+";

export default function DormantPage() {
  const { t, ts } = useT();
  const [bucket, setBucket] = useState<Bucket>("all");
  const [sortAsc, setSortAsc] = useState(false);
  const { data, error, loading, reload } = useApi<Data>(`/dormant${bucket === "all" ? "" : `?bucket=${encodeURIComponent(bucket)}`}`);
  const toast = useToast();
  const router = useRouter();
  const [running, setRunning] = useState(false);
  const [importing, setImporting] = useState(false);
  const [emailing, setEmailing] = useState(false);
  const can = useCan();
  const m = data?.metrics;
  const rows = [...(data?.rows ?? [])].sort((a, b) => (sortAsc ? a.ltv - b.ltv : b.ltv - a.ltv));

  const start = async (id: string) => {
    try { await post("/actions/manual", { patient_id: id, kind: "reactivation" }); toast(t("Outreach started. The message is being prepared.")); router.push("/"); }
    catch (e) { toast(e instanceof Error ? e.message : t("Could not start outreach"), true); }
  };

  const runRules = async () => {
    setRunning(true);
    try { const r = await post<{ created: number }>("/rules/run"); toast(t("Rules updated. {n} new actions.", { n: r.created })); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Could not run the rules"), true); }
    finally { setRunning(false); }
  };

  return (
    <section className="page page--active">
      <Crumb items={[t("Workspace"), t("Intelligence"), t("Dormant patients")]} />
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <h1 className="h1" style={{ margin: 0 }}>{t("Dormant patients")}</h1>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {can("data.import") && <button className="conn__btn" onClick={() => setImporting(true)}>{t("Import client file")}</button>}
          {can("messages.bulk_send") && <button className="conn__btn" onClick={() => setEmailing(true)}>{t("Start campaign")}</button>}
          {can("messages.send") && <button className="conn__btn conn__btn--primary" disabled={running} onClick={runRules}>{running ? t("Running…") : t("Run rules")}</button>}
        </div>
      </div>
      {importing && <ClientFileModal onClose={() => setImporting(false)} onDone={() => { void reload(); }} />}
      {emailing && <CampaignWizard onClose={() => setEmailing(false)} onDone={() => { void reload(); }} />}
      <div className="sub">{t("Patients who've already lapsed. Ranked by recovery value.")}</div>

      <div className="metrics">
        <Metric label={t("Total dormant")} value={m ? String(m.total.value) : "–"} delta={ts(m?.total.text)} />
        <Metric label={t("Estimated recovery value")} value={m ? money(m.estimate.value) : "–"} delta={ts(m?.estimate.text)}
          note={m && m.estimate.model === "new" && m.estimate.high ? t("Likely {low}–{high} (range from recovery-rate uncertainty)", { low: money(m.estimate.low ?? 0), high: money(m.estimate.high) }) : null} />
        <Metric label={t("In active outreach")} value={m ? String(m.in_outreach.value) : "–"} delta={ts(m?.in_outreach.text)} />
        <Metric label={t("Recovered last 30d")} value={m ? String(m.recovered.value) : "–"} delta={ts(m?.recovered.text)} />
      </div>

      <div className="chips" style={{ marginBottom: "1.5rem" }}>
        {([["all", t("All dormant")], ["60-120", t("60–120 days")], ["120-180", t("120–180 days")], ["180+", t("180+ days")]] as [Bucket, string][]).map(([k, label]) => (
          <button key={k} className={`chip${k === bucket ? " chip--active" : ""}`} onClick={() => setBucket(k)}>{label}</button>
        ))}
        <MenuChip label={sortAsc ? t("Value: low to high") : t("By value")} options={[{ key: "desc", label: t("Highest value first") }, { key: "asc", label: t("Lowest value first") }]} onPick={(k) => setSortAsc(k === "asc")} />
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={56} /> : rows.length === 0 ? (
        <Empty title={t("No dormant patients")} text={t("Patients who have not visited for 60 days or more appear here.")} />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>{t("Patient")}</th><th>{t("Days silent")}</th><th>{t("Treatment history")}</th><th>{t("LTV")}</th><th>{t("Last visit")}</th><th></th></tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.patient_id}>
                  <td><div className="table__name"><Link href={`/patients/${p.patient_id}`} className="name-link">{p.name}</Link></div><div className="table__sub">{p.sub}</div><PermissionLink patientId={p.patient_id} /></td>
                  <td>{p.days ?? "–"} {t("days")}</td>
                  <td style={{ color: "var(--av-text-muted)", fontSize: 13 }}>{ts(p.history)}</td>
                  <td>{money(p.ltv)}</td>
                  <td className="nowrap" style={{ color: "var(--av-text-muted)" }}>{ts(p.last_visit)}</td>
                  <td>{can("messages.send") && <button className="table__btn" disabled={p.in_outreach} onClick={() => start(p.patient_id)}>{p.in_outreach ? t("In outreach") : t("Start outreach")}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
