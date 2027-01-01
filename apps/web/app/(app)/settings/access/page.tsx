"use client";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { Empty, ErrorState, Loading } from "@/components/ui";
import { useT } from "@/lib/i18n";

type Entry = {
  id: string; at: string; who: string; is_avishkar: boolean;
  kind: string; method: string; path: string; patient: string | null; patient_id: string | null;
};
type Log = { entries: Entry[]; people: string[] };

export default function AccessPage() {
  const { t } = useT();
  const [who, setWho] = useState("");
  const [patientsOnly, setPatientsOnly] = useState(true);
  const [days, setDays] = useState(7);

  const q = new URLSearchParams({ days: String(days) });
  if (who) q.set("who", who);
  if (patientsOnly) q.set("patients_only", "true");
  const { data, error, loading, reload } = useApi<Log>(`/audit/access?${q}`);

  const when = (iso: string) => new Date(iso).toLocaleString(undefined,
    { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });

  return (
    <>
      <h2 className="h2">{t("Record of access")}</h2>
      <div className="sub">
        {t("Who opened a patient's record. The Audit log says what was done; this says who looked, staff and Avishkar alike.")}
      </div>

      <div className="chips">
        <button className={`chip ${who === "" ? "chip--active" : ""}`} onClick={() => setWho("")}>{t("Everyone")}</button>
        {(data?.people ?? []).map((e) => (
          <button key={e} className={`chip ${who === e ? "chip--active" : ""}`} onClick={() => setWho(e)}>{e}</button>
        ))}
        <button className={`chip ${patientsOnly ? "chip--active" : ""}`} onClick={() => setPatientsOnly(!patientsOnly)}>
          {t("Patient records only")}
        </button>
        <button className={`chip ${days === 30 ? "chip--active" : ""}`} onClick={() => setDays(days === 30 ? 7 : 30)}>
          {days === 30 ? t("Last 30 days") : t("Last 7 days")}
        </button>
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={40} /> :
        !data || data.entries.length === 0 ? (
          <Empty title={t("Nothing yet")} text={t("Nobody has opened a patient's record in this period.")} />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr>
                <th>{t("When")}</th><th>{t("Who")}</th><th>{t("Patient")}</th><th>{t("What")}</th>
              </tr></thead>
              <tbody>
                {data.entries.map((e) => (
                  <tr key={e.id}>
                    <td style={{ fontSize: 13, whiteSpace: "nowrap" }}>{when(e.at)}</td>
                    <td style={{ fontSize: 13 }}>
                      {e.who}
                      {e.is_avishkar && <div className="table__sub">{t("Avishkar support")}</div>}
                    </td>
                    <td style={{ fontSize: 13 }}>{e.patient ?? <span className="table__sub">—</span>}</td>
                    <td style={{ fontSize: 13 }}>{e.kind === "read" ? t("Looked at it") : t("Changed something")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </>
  );
}
