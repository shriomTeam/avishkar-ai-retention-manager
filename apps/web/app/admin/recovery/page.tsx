"use client";
import { post, useApi } from "@/lib/api";
import { AdminShell } from "@/components/admin-shell";
import { useToast } from "@/components/toast";
import { Empty, ErrorState, Loading } from "@/components/ui";

type Model = "legacy" | "new";
type Clinic = { id: string; name: string; industry: string; shown: Model };
type Err = { new_value: number | null; legacy_value: number | null; new_returners: number | null; legacy_returners: number | null; in_range: boolean | null };
type Prediction = {
  tenant_id: string; clinic: string; day: string; industry: string; shown: Model; dormant: number; rate: number;
  complete: boolean; days_elapsed: number;
  new: { value: number; low: number; high: number; returners: number };
  legacy: { value: number; returners: number };
  actual: { revenue: number; returners: number };
  error: Err;
};
type Summary = { industry: string; predictions: number; new_value_error: number | null; legacy_value_error: number | null; new_returners_error: number | null; legacy_returners_error: number | null; in_range: number };
type Data = { clinics: Clinic[]; summary: Summary[]; predictions: Prediction[] };

const INDUSTRY: Record<string, string> = { medspa: "Med spa", aesthetic: "Aesthetic practice" };
const small = { fontSize: 13, color: "var(--av-text-muted)" } as const;
const amount = (v: number) => Math.round(v).toLocaleString();
const pct = (v: number | null) => (v === null ? "—" : `${v > 0 ? "+" : ""}${Math.round(v * 100)}%`);
const abs = (v: number | null) => (v === null ? "—" : `${Math.round(v * 100)}%`);

export default function RecoveryAdminPage() {
  return <AdminShell><Recovery /></AdminShell>;
}

function Recovery() {
  const { data, error, loading, reload } = useApi<Data>("/admin/recovery-accuracy");
  const toast = useToast();

  const switchTo = async (c: Clinic, model: Model) => {
    try {
      await post(`/admin/clinics/${c.id}/recovery-estimate`, { model });
      toast(`${c.name} now sees the ${model === "new" ? "new" : "old"} estimate.`);
      void reload();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Could not switch the estimate");
    }
  };

  return (
    <section className="page page--active" style={{ margin: "0 auto" }}>
      <h1 className="h1">Recovery estimate</h1>
      <div className="sub">
        The estimated recovery value on Dormant patients, old formula against new. Both are recorded once a week for every
        clinic. After 90 days each prediction is compared with what those dormant patients actually spent in completed visits.
        Switch a clinic to the new estimate once it has proved closer.
      </div>
      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={3} height={56} /> : data && (
        <>
          <h2 className="h2" style={{ marginTop: 24 }}>Accuracy by kind of practice</h2>
          <p style={small}>Average size of the error, over finished 90-day windows. Lower is better. “In range” is how often the actual revenue fell inside the new estimate’s range.</p>
          {data.summary.length === 0 ? <Empty title="No finished windows yet" text="The first results show 90 days after the first recorded prediction." /> : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Practice</th><th>Predictions</th><th>Revenue error, new</th><th>Revenue error, old</th><th>Patients error, new</th><th>Patients error, old</th><th>In range</th></tr></thead>
                <tbody>
                  {data.summary.map((s) => (
                    <tr key={s.industry}>
                      <td>{INDUSTRY[s.industry] ?? s.industry}</td><td>{s.predictions}</td>
                      <td>{abs(s.new_value_error)}</td><td>{abs(s.legacy_value_error)}</td>
                      <td>{abs(s.new_returners_error)}</td><td>{abs(s.legacy_returners_error)}</td>
                      <td>{Math.round(s.in_range * 100)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h2 className="h2" style={{ marginTop: 24 }}>What each clinic sees</h2>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Clinic</th><th>Practice</th><th>Shown</th><th></th></tr></thead>
              <tbody>
                {data.clinics.map((c) => (
                  <tr key={c.id}>
                    <td className="table__name">{c.name}</td>
                    <td>{INDUSTRY[c.industry] ?? c.industry}</td>
                    <td>{c.shown === "new" ? "New estimate" : "Old estimate"}</td>
                    <td>
                      <button className="table__btn table__btn--ghost" onClick={() => switchTo(c, c.shown === "new" ? "legacy" : "new")}>
                        {c.shown === "new" ? "Switch back to old" : "Switch to new"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h2 className="h2" style={{ marginTop: 24 }}>Recorded predictions</h2>
          <p style={small}>Error is prediction against actual, as a share of actual: +20% means the prediction was 20% too high. Amounts are in each clinic’s currency.</p>
          {data.predictions.length === 0 ? <Empty title="No predictions yet" text="The daily job records the first one at its next run." /> : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Clinic</th><th>Week of</th><th>Dormant</th><th>New</th><th>Old</th><th>Actual so far</th><th>Error, new</th><th>Error, old</th></tr></thead>
                <tbody>
                  {data.predictions.map((p) => (
                    <tr key={`${p.tenant_id}-${p.day}`}>
                      <td><div className="table__name">{p.clinic}</div><div className="table__sub">{INDUSTRY[p.industry] ?? p.industry} · saw {p.shown === "new" ? "new" : "old"}</div></td>
                      <td>{p.day}<div className="table__sub">{p.complete ? "90 days done" : `day ${p.days_elapsed} of 90`}</div></td>
                      <td>{p.dormant.toLocaleString()}</td>
                      <td>{amount(p.new.value)}<div className="table__sub">{amount(p.new.low)}–{amount(p.new.high)} · {p.new.returners} patients</div></td>
                      <td>{amount(p.legacy.value)}<div className="table__sub">{p.legacy.returners} patients</div></td>
                      <td>{amount(p.actual.revenue)}<div className="table__sub">{p.actual.returners} patients</div></td>
                      <td>{pct(p.error.new_value)}{p.error.in_range !== null && <div className="table__sub">{p.error.in_range ? "in range" : "outside range"}</div>}</td>
                      <td>{pct(p.error.legacy_value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
