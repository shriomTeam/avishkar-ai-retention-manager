"use client";
import { useMemo, useState } from "react";
import { post, useApi, money } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Chips, Crumb, Empty, ErrorState, Loading, MenuChip, Metric, pillClass } from "@/components/ui";

type Delta = { text: string; bad: boolean } | null;
type Data = {
  metrics: { critical: { value: number; delta: Delta }; high: { value: number; delta: Delta }; watch: { value: number; delta: Delta }; recovered: { value: number; text: string } };
  rows: { patient_id: string; name: string; sub: string; score: number; level: string; signal: string; predicted: string; ltv: number; in_outreach: boolean }[];
};
type Level = "all" | "critical" | "high" | "watch";

export default function AtRiskPage() {
  const [level, setLevel] = useState<Level>("all");
  const [treatment, setTreatment] = useState<string | null>(null);
  const { data, error, loading, reload } = useApi<Data>(`/at-risk${level === "all" ? "" : `?level=${level}`}`);
  const { data: all } = useApi<Data>("/at-risk");
  const toast = useToast();

  const treatments = useMemo(() => [...new Set((data?.rows ?? []).map((r) => r.sub.split(" · ")[0]).filter(Boolean))], [data]);
  const rows = (data?.rows ?? []).filter((r) => !treatment || r.sub.startsWith(treatment));
  const m = all?.metrics ?? data?.metrics;

  const add = async (id: string) => {
    try { await post("/actions/manual", { patient_id: id, kind: "recall" }); toast("Added to Today. The AI is writing the draft."); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : "Could not add", true); }
  };

  const chips: { key: Level; label: string }[] = [
    { key: "all", label: "All risk" },
    { key: "critical", label: `Critical (${m?.critical.value ?? 0})` },
    { key: "high", label: `High (${m?.high.value ?? 0})` },
    { key: "watch", label: `Watch (${m?.watch.value ?? 0})` },
  ];

  return (
    <section className="page page--active">
      <Crumb items={["Workspace", "Intelligence", "At-risk patients"]} />
      <h1 className="h1">At-risk patients</h1>
      <div className="sub">Still active, but showing churn signals. Intervene before they lapse — not after.</div>

      <div className="metrics">
        <Metric label="Critical" value={String(m?.critical.value ?? "–")} delta={m?.critical.delta?.text} down={m?.critical.delta?.bad} />
        <Metric label="High risk" value={String(m?.high.value ?? "–")} delta={m?.high.delta?.text} down={m?.high.delta?.bad} />
        <Metric label="Watch list" value={String(m?.watch.value ?? "–")} delta={m?.watch.delta?.text} down={m?.watch.delta?.bad} />
        <Metric label="Recovered this month" value={String(m?.recovered.value ?? "–")} delta={m?.recovered.text} />
      </div>

      <div className="chips" style={{ marginBottom: "1.5rem" }}>
        {chips.map((c) => (
          <button key={c.key} className={`chip${c.key === level ? " chip--active" : ""}`} onClick={() => { setLevel(c.key); setTreatment(null); }}>{c.label}</button>
        ))}
        <MenuChip label={treatment ? `Treatment: ${treatment}` : "By treatment"} active={!!treatment}
          options={[{ key: "", label: "All treatments" }, ...treatments.map((t) => ({ key: t, label: t }))]}
          onPick={(k) => setTreatment(k || null)} />
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={56} /> : rows.length === 0 ? (
        <Empty title="No at-risk patients" text="Patients appear here after a sync and the daily rules run." />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Patient</th><th>Risk score</th><th>Signal</th><th>Predicted lapse</th><th>LTV</th><th></th></tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.patient_id}>
                  <td><div className="table__name">{p.name}</div><div className="table__sub">{p.sub}</div></td>
                  <td><span className={pillClass(p.level)}>{p.score} · {p.level[0].toUpperCase() + p.level.slice(1)}</span></td>
                  <td style={{ color: "var(--av-text-muted)", fontSize: 13 }}>{p.signal}</td>
                  <td>{p.predicted}</td>
                  <td>{money(p.ltv)}</td>
                  <td><button className="table__btn" disabled={p.in_outreach} onClick={() => add(p.patient_id)}>{p.in_outreach ? "In Today" : "Add to Today"}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
