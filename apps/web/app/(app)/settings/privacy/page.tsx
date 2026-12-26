"use client";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { useCan } from "@/components/me";
import { PermissionLink } from "@/components/permission";
import { Empty, ErrorState, Loading, SectionHead } from "@/components/ui";
import { useT } from "@/lib/i18n";

type Found = { id: string; name: string; email: string | null; phone: string | null };

/** A request can come from any patient, also one who is on no list, so owners find them here. */
export default function PatientRequestsPage() {
  const { t } = useT();
  const can = useCan();
  const [q, setQ] = useState("");
  if (!can("patients.data")) return <Empty title={t("Only owners can handle patient requests.")} />;
  return (
    <div>
      <SectionHead title={t("Patient requests")} sub={t("Find a patient to give them a copy of their data, or to delete it.")} />
      <input className="input" style={{ maxWidth: 360 }} value={q} onChange={(e) => setQ(e.target.value)}
        placeholder={t("Search by name, email or phone")} aria-label={t("Search by name, email or phone")} />
      {q.trim().length >= 2 && <Results q={q.trim()} />}
    </div>
  );
}

function Results({ q }: { q: string }) {
  const { t } = useT();
  const { data, error, reload } = useApi<Found[]>(`/privacy/patients?q=${encodeURIComponent(q)}`);
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!data) return <Loading rows={3} height={32} />;
  if (!data.length) return <Empty title={t("No patient found")} />;
  return (
    <ul style={{ listStyle: "none", padding: 0, marginTop: 12 }}>
      {data.map((p) => (
        <li key={p.id} style={{ padding: "8px 0", borderTop: "1px solid rgba(128,128,128,.25)" }}>
          <strong>{p.name}</strong>
          <div style={{ fontSize: 13, opacity: 0.75 }}>{[p.email, p.phone].filter(Boolean).join(" · ")}</div>
          <PermissionLink patientId={p.id} />
        </li>
      ))}
    </ul>
  );
}
