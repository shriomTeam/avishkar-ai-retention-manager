"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useCan } from "@/components/me";
import { post, useApi, money } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Chips, Crumb, Empty, ErrorState, Loading, MenuChip, Metric, pillClass } from "@/components/ui";
import { useT } from "@/lib/i18n";
import { PermissionLink } from "@/components/permission";

type Delta = { text: string; bad: boolean } | null;
type Data = {
  metrics: { critical: { value: number; delta: Delta }; high: { value: number; delta: Delta }; watch: { value: number; delta: Delta }; recovered: { value: number; text: string } };
  rows: { patient_id: string; name: string; sub: string; score: number; level: string; signal: string; predicted: string; ltv: number; in_outreach: boolean }[];
};
type Level = "all" | "critical" | "high" | "watch";

export default function AtRiskPage() {
  const can = useCan();
  const { t, ts } = useT();
  const [level, setLevel] = useState<Level>("all");
  const [treatment, setTreatment] = useState<string | null>(null);
  const { data, error, loading, reload } = useApi<Data>(`/at-risk${level === "all" ? "" : `?level=${level}`}`);
  const { data: all } = useApi<Data>("/at-risk");
  const toast = useToast();

  const treatments = useMemo(() => [...new Set((data?.rows ?? []).map((r) => r.sub.split(" · ")[0]).filter(Boolean))], [data]);
  const rows = (data?.rows ?? []).filter((r) => !treatment || r.sub.startsWith(treatment));
  const m = all?.metrics ?? data?.metrics;

  const add = async (id: string) => {
    try { await post("/actions/manual", { patient_id: id, kind: "recall" }); toast(t("Added to Today. The message is being prepared.")); await reload(); }
    catch (e) { toast(e instanceof Error ? e.message : t("Could not add"), true); }
  };

  const chips: { key: Level; label: string }[] = [
    { key: "all", label: t("All risk") },
    { key: "critical", label: t("Critical ({n})", { n: m?.critical.value ?? 0 }) },
    { key: "high", label: t("High ({n})", { n: m?.high.value ?? 0 }) },
    { key: "watch", label: t("Watch ({n})", { n: m?.watch.value ?? 0 }) },
  ];

  return (
    <section className="page page--active">
      <Crumb items={[t("Workspace"), t("Intelligence"), t("At-risk patients")]} />
      <h1 className="h1">{t("At-risk patients")}</h1>
      <div className="sub">{t("Still active, but showing churn signals. Intervene before they lapse — not after.")}</div>

      <div className="metrics">
        <Metric label={t("Critical")} value={String(m?.critical.value ?? "–")} delta={ts(m?.critical.delta?.text)} down={m?.critical.delta?.bad} />
        <Metric label={t("High risk")} value={String(m?.high.value ?? "–")} delta={ts(m?.high.delta?.text)} down={m?.high.delta?.bad} />
        <Metric label={t("Watch list")} value={String(m?.watch.value ?? "–")} delta={ts(m?.watch.delta?.text)} down={m?.watch.delta?.bad} />
        <Metric label={t("Recovered this month")} value={String(m?.recovered.value ?? "–")} delta={ts(m?.recovered.text)} />
      </div>

      <div className="chips" style={{ marginBottom: "1.5rem" }}>
        {chips.map((c) => (
          <button key={c.key} className={`chip${c.key === level ? " chip--active" : ""}`} onClick={() => { setLevel(c.key); setTreatment(null); }}>{c.label}</button>
        ))}
        <MenuChip label={treatment ? t("Treatment: {name}", { name: treatment }) : t("By treatment")} active={!!treatment}
          options={[{ key: "", label: t("All treatments") }, ...treatments.map((x) => ({ key: x, label: x }))]}
          onPick={(k) => setTreatment(k || null)} />
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={56} /> : rows.length === 0 ? (
        <Empty title={t("No at-risk patients")} text={t("Patients appear here after a sync and the daily rules run.")} />
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>{t("Patient")}</th><th>{t("Risk score")}</th><th>{t("Signal")}</th><th>{t("Predicted lapse")}</th><th>{t("LTV")}</th><th></th></tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.patient_id}>
                  <td><div className="table__name"><Link href={`/patients/${p.patient_id}`} className="name-link">{p.name}</Link></div><div className="table__sub">{ts(p.sub)}</div><PermissionLink patientId={p.patient_id} /></td>
                  <td><span className={pillClass(p.level)}>{p.score} · {ts(p.level[0].toUpperCase() + p.level.slice(1))}</span></td>
                  <td style={{ color: "var(--av-text-muted)", fontSize: 13 }}>{ts(p.signal)}</td>
                  <td>{ts(p.predicted)}</td>
                  <td>{money(p.ltv)}</td>
                  <td>{can("messages.send") && <button className="table__btn" disabled={p.in_outreach} onClick={() => add(p.patient_id)}>{p.in_outreach ? t("In Today") : t("Add to Today")}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
