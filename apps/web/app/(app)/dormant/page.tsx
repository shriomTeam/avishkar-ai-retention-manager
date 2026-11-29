"use client";
import { useState } from "react";
import { post, useApi, money } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Crumb, Empty, ErrorState, Loading, MenuChip, Metric } from "@/components/ui";

type Data = {
  metrics: { total: { value: number; text: string }; estimate: { value: number; text: string }; in_outreach: { value: number; text: string }; recovered: { value: number; text: string } };
  rows: { patient_id: string; name: string; sub: string; days: number | null; history: string; ltv: number; last_visit: string; in_outreach: boolean }[];
};
type Bucket = "all" | "60-120" | "120-180" | "180+";

export default function DormantPage() {
  const [bucket, setBucket] = useState<Bucket>("all");
  const [sortAsc, setSortAsc] = useState(false);
  const { data, error, loading, reload } = useApi<Data>(`/dormant${bucket === "all" ? "" : `?bucket=${encodeURIComponent(bucket)}`}`);
  const toast = useToast();
  const m = data?.metrics;
  const rows = [...(data?.rows ?? [])].sort((a, b) => (sortAsc ? a.ltv - b.ltv : b.ltv - a.ltv));

  const start = async (id: string) => {
    try { await post("/actions/manual", { patient_id: id, kind: "reactivation" }); toast("Outreach started. The AI is writing the draft."); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : "Could not start outreach", true); }
  };

  return (
    <section className="page page--active">
      <Crumb items={["Workspace", "Intelligence", "Dormant patients"]} />
      <h1 className="h1">Dormant patients</h1>
      <div className="sub">Patients who&apos;ve already lapsed. Ranked by recovery value.</div>

      <div className="metrics">
        <Metric label="Total dormant" value={m ? String(m.total.value) : "–"} delta={m?.total.text} />
        <Metric label="Estimated recovery value" value={m ? money(m.estimate.value) : "–"} delta={m?.estimate.text} />
        <Metric label="In active outreach" value={m ? String(m.in_outreach.value) : "–"} delta={m?.in_outreach.text} />
        <Metric label="Recovered last 30d" value={m ? String(m.recovered.value) : "–"} delta={m?.recovered.text} />
      </div>

      <div className="chips" style={{ marginBottom: "1.5rem" }}>
        {([["all", "All dormant"], ["60-120", "60–120 days"], ["120-180", "120–180 days"], ["180+", "180+ days"]] as [Bucket, string][]).map(([k, label]) => (
          <button key={k} className={`chip${k === bucket ? " chip--active" : ""}`} onClick={() => setBucket(k)}>{label}</button>
        ))}
        <MenuChip label={sortAsc ? "Value: low to high" : "By value"} options={[{ key: "desc", label: "Highest value first" }, { key: "asc", label: "Lowest value first" }]} onPick={(k) => setSortAsc(k === "asc")} />
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={56} /> : rows.length === 0 ? (
        <Empty title="No dormant patients" text="Patients who have not visited for 60 days or more appear here." />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Patient</th><th>Days silent</th><th>Treatment history</th><th>LTV</th><th>Last visit</th><th></th></tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.patient_id}>
                  <td><div className="table__name">{p.name}</div><div className="table__sub">{p.sub}</div></td>
                  <td>{p.days ?? "–"} days</td>
                  <td style={{ color: "var(--av-text-muted)", fontSize: 13 }}>{p.history}</td>
                  <td>{money(p.ltv)}</td>
                  <td style={{ color: "var(--av-text-muted)" }}>{p.last_visit}</td>
                  <td><button className="table__btn" disabled={p.in_outreach} onClick={() => start(p.patient_id)}>{p.in_outreach ? "In outreach" : "Start outreach"}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
