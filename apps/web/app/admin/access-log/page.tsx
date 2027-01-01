"use client";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { AdminShell } from "@/components/admin-shell";
import { Empty, ErrorState, Loading } from "@/components/ui";

type Entry = {
  id: string; at: string; email: string; clinic: string; clinic_id: string;
  kind: string; method: string; route: string; path: string; patient_id: string | null;
};
type Log = { entries: Entry[]; people: string[] };

export default function AccessLogPage() {
  return <AdminShell><AccessLog /></AdminShell>;
}

const when = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });

function AccessLog() {
  const [who, setWho] = useState("");
  const [patientsOnly, setPatientsOnly] = useState(false);
  const q = new URLSearchParams();
  if (who) q.set("email", who);
  if (patientsOnly) q.set("patients_only", "true");
  const { data, error, loading, reload } = useApi<Log>(`/admin/access-log${q.toString() ? `?${q}` : ""}`);

  return (
    <section className="page page--active" style={{ margin: "0 auto" }}>
      <h1 className="h1">Avishkar access log</h1>
      <div className="sub">
        What our own people reached inside clinics, <strong>reads included</strong>. A clinic&apos;s activity log
        holds what happened to that clinic and records changes; this one is ours, spans every clinic, and answers
        who opened a patient&apos;s record. Rows hold patient ids, never names. A request that failed is not here,
        because it is written with the work it did — so what you see is what actually happened.
      </div>

      <div className="chips">
        <button className={`chip ${who === "" ? "chip--active" : ""}`} onClick={() => setWho("")}>Everyone</button>
        {(data?.people ?? []).map((p) => (
          <button key={p} className={`chip ${who === p ? "chip--active" : ""}`} onClick={() => setWho(p)}>{p}</button>
        ))}
        <button className={`chip ${patientsOnly ? "chip--active" : ""}`} onClick={() => setPatientsOnly(!patientsOnly)}>
          Patient records only
        </button>
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={40} /> :
        !data || data.entries.length === 0 ? (
          <Empty title="Nothing yet" text="No Avishkar person has been inside a clinic with these filters." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>When</th><th>Who</th><th>Clinic</th><th>What</th><th>Patient</th></tr></thead>
              <tbody>
                {data.entries.map((e) => (
                  <tr key={e.id}>
                    <td style={{ fontSize: 13, whiteSpace: "nowrap" }}>{when(e.at)}</td>
                    <td style={{ fontSize: 13 }}>{e.email}</td>
                    <td style={{ fontSize: 13 }}>{e.clinic || <span className="table__sub">—</span>}</td>
                    <td style={{ fontSize: 13 }}>
                      <span className="table__name">{e.kind === "read" ? "Read" : "Changed"}</span>
                      <div className="table__sub">{e.method} {e.path}</div>
                    </td>
                    <td style={{ fontSize: 13 }}>
                      {e.patient_id ? <code>{e.patient_id.slice(0, 8)}</code> : <span className="table__sub">—</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </section>
  );
}
