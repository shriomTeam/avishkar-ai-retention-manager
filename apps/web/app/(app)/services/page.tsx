"use client";
// Services: the clinic's one list of services. Nurture uses it for when a client should come back, and admin uses it
// for the criteria of the clinic's message templates. Start here: upload a file or add services by hand.
import Link from "next/link";
import { useState } from "react";
import { api, ago, money, post, useApi } from "@/lib/api";
import { useCan } from "@/components/me";
import { useToast } from "@/components/toast";
import { Crumb, Empty, ErrorState, Loading, Metric, Modal } from "@/components/ui";
import { T, useT } from "@/lib/i18n";

export type Service = {
  id: string; name: string; category: string | null; family: string; interval_days: number | null; is_addon: boolean;
  enabled: boolean; duration_minutes: number | null; price: number | null; notes: string; source: "rule" | "ai" | "staff" | "file";
  reason: string; visits: number; updated_at: string | null;
};
type Page = { services: Service[]; last_upload: { filename: string; created_at: string; status: string } | null };
type UploadResult = { services: number; new_services: number; updated_services: number; kept_services: number; ai_intervals: number; kind: "visits" | "list"; sheet: string; problems: string[] };

const SOURCE: Record<Service["source"], string> = { rule: T("Rule"), ai: T("AI"), staff: T("Set by you"), file: T("From file") };
const FILTERS = [["all", T("All")], ["reminder", T("With a reminder")], ["none", T("No reminder")], ["off", T("Switched off")]] as const;

export default function ServicesPage() {
  const { t, tn, mt } = useT();
  const can = useCan();
  const manage = can("templates.manage"); // the permission that edited services before they had their own page
  const canImport = can("data.import");
  const toast = useToast();
  const { data, error, loading, reload } = useApi<Page>("/services");
  const [editing, setEditing] = useState<Service | "new" | null>(null);
  const [uploading, setUploading] = useState(false);
  const [asking, setAsking] = useState(false);
  const [filter, setFilter] = useState<(typeof FILTERS)[number][0]>("all");
  const [q, setQ] = useState("");

  const rows = data?.services ?? [];
  const shown = rows.filter((s) => (filter === "all" || (filter === "off" ? !s.enabled : filter === "reminder" ? s.enabled && !!s.interval_days : s.enabled && !s.interval_days))
    && (!q || `${s.name} ${s.category ?? ""} ${s.family}`.toLowerCase().includes(q.toLowerCase())));
  const withReminder = rows.filter((s) => s.enabled && s.interval_days).length;
  const toCheck = rows.filter((s) => s.enabled && (s.source === "rule" || s.source === "ai") && !s.is_addon).length;

  const again = async () => {
    setAsking(true);
    try {
      const r = await post<{ updated: number; ai: boolean; asked: number }>("/services/suggest");
      toast(r.asked === 0 ? t("Every service was set by you or a file, so the AI was not asked.") : r.ai ? t("The AI updated {n} services. Services you or a file set were kept.", { n: r.updated }) : t("The AI is not available right now. The intervals were not changed."), !r.ai);
      await reload();
    } catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
    finally { setAsking(false); }
  };

  return (
    <section className="page page--active">
      <Crumb items={[t("Workspace"), t("Clinic"), t("Services")]} />
      <div className="nurture__head svc__head">
        <div>
          <h1 className="h1">{t("Services")}</h1>
          <div className="sub">{t("Everything your clinic offers, in one list. Nurture uses it to know when each client should come back, and your message templates and their criteria are built from it.")}</div>
        </div>
        {rows.length > 0 && <div className="nurture__actions">
          {canImport && <button className="table__btn table__btn--ghost" onClick={() => setUploading(true)}><i className="ti ti-upload" aria-hidden="true" /> {t("Upload services file")}</button>}
          {manage && <button className="table__btn" onClick={() => setEditing("new")}><i className="ti ti-plus" aria-hidden="true" /> {t("Add service")}</button>}
        </div>}
      </div>

      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Loading rows={4} height={48} /> : rows.length === 0 ? (
        <div className="card svc__start">
          <i className="ti ti-list-details" aria-hidden="true" />
          <div>
            <div className="card__title">{t("Start with your services")}</div>
            <p>{t("Add the services your clinic offers before anything else: how long they take, their price, and after how many days a client should come back. Three ways to start:")}</p>
            <ol className="svc__steps">
              <li>{t("Upload your price list, or our template filled in (CSV or Excel).")} <a href="/api/services/template.csv">{t("Download the template")}</a></li>
              <li>{t("Or upload a visits export from your booking software (Planity, Fresha…): its services are read, with their category, duration and price. No client is saved from it.")}</li>
              <li>{t("Or add each service by hand.")}</li>
            </ol>
            <div className="svc__start-actions">
              {canImport && <button className="table__btn" onClick={() => setUploading(true)}><i className="ti ti-upload" aria-hidden="true" /> {t("Upload services file")}</button>}
              {manage && <button className="table__btn table__btn--ghost" onClick={() => setEditing("new")}><i className="ti ti-plus" aria-hidden="true" /> {t("Add service")}</button>}
            </div>
            {!manage && !canImport && <p>{t("Ask the account owner to add the clinic's services.")}</p>}
            <p className="table__sub">{t("Then import your clients in Settings > Data import.")} <Link href="/settings/import">{t("Open Data import")}</Link></p>
          </div>
        </div>
      ) : (
        <>
          <div className="metrics">
            <Metric label={t("Services")} value={String(rows.length)} delta={data?.last_upload ? t("Last file: {when}", { when: ago(data.last_upload.created_at) }) : null} />
            <Metric label={t("With a reminder")} value={String(withReminder)} />
            <Metric label={t("Suggested, not checked yet")} value={String(toCheck)} note={toCheck ? t("Set by our rules or the AI: check the days") : null} />
            <Metric label={t("Switched off")} value={String(rows.filter((s) => !s.enabled).length)} />
          </div>
          <div className="nurture__bar">
            <div className="chips" style={{ margin: 0 }}>
              {FILTERS.map(([k, label]) => <button key={k} className={`chip${filter === k ? " chip--active" : ""}`} onClick={() => setFilter(k)}>{t(label)}</button>)}
            </div>
            <div className="svc__tools">
              <input className="input svc__search" type="search" placeholder={t("Search services")} value={q} onChange={(e) => setQ(e.target.value)} aria-label={t("Search services")} />
              {manage && <button className="table__btn table__btn--ghost" disabled={asking} onClick={again}
                title={t("When the AI suggests the days, it gets the service names and categories only, never anything about a client.")}>
                <i className="ti ti-sparkles" aria-hidden="true" /> {asking ? t("Asking the AI…") : t("Ask the AI again")}</button>}
            </div>
          </div>
          {shown.length === 0 ? <Empty title={t("No service matches")} /> : (
            <div className="table-wrap">
              <table className="table nurture__table svc__table">
                <thead><tr><th>{t("Service")}</th><th>{t("Duration")}</th><th>{t("Price")}</th><th>{t("Rebook after")}</th><th>{t("Reminder group")}</th><th>{t("Visits")}</th><th /></tr></thead>
                <tbody>
                  {shown.map((s) => (
                    <tr key={s.id} className={s.enabled ? undefined : "nurture__off"}>
                      <td>
                        <div className="table__name nurture__clip" title={s.name}>{s.name}</div>
                        <div className="table__sub nurture__reason">
                          {s.category && <>{s.category} · </>}
                          <span className={`nurture__src nurture__src--${s.source === "file" ? "staff" : s.source}`}>{t(SOURCE[s.source])}</span>
                          {s.is_addon && <span className="nurture__src">{t("Add-on")}</span>}
                          {!s.enabled && <span className="nurture__src">{t("Off")}</span>}
                          {s.reason && (s.source === "rule" || s.source === "ai") ? ` ${mt(s.reason)}` : ""}
                        </div>
                      </td>
                      <td>{s.duration_minutes ? t("{n} min", { n: s.duration_minutes }) : "–"}</td>
                      <td>{s.price != null ? money(s.price) : "–"}</td>
                      <td>{s.is_addon ? <span className="table__sub">{t("Sold with another service")}</span> : s.interval_days ? tn(s.interval_days, "{n} day", "{n} days") : <span className="table__sub">{t("No reminder")}</span>}</td>
                      <td>{s.family || "–"}</td>
                      <td>{s.visits}</td>
                      <td>{manage && <button className="table__btn table__btn--ghost" onClick={() => setEditing(s)}>{t("Edit")}</button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      {editing && <ServiceModal service={editing === "new" ? null : editing} groups={[...new Set(rows.map((s) => s.family).filter(Boolean))]}
        onClose={() => setEditing(null)} onSaved={() => { setEditing(null); void reload(); }} />}
      {uploading && <UploadModal onClose={() => setUploading(false)} onDone={() => void reload()} />}
    </section>
  );
}

function ServiceModal({ service, groups, onClose, onSaved }: { service: Service | null; groups: string[]; onClose: () => void; onSaved: () => void }) {
  const { t } = useT();
  const toast = useToast();
  const [name, setName] = useState(service?.name ?? "");
  const [category, setCategory] = useState(service?.category ?? "");
  const [duration, setDuration] = useState(service?.duration_minutes ? String(service.duration_minutes) : "");
  const [price, setPrice] = useState(service?.price != null ? String(service.price) : "");
  const [reminder, setReminder] = useState(service ? !!service.interval_days && !service.is_addon : true);
  const [days, setDays] = useState(service?.interval_days ? String(service.interval_days) : "");
  const [family, setFamily] = useState(service?.family ?? "");
  const [addon, setAddon] = useState(service?.is_addon ?? false);
  const [enabled, setEnabled] = useState(service?.enabled ?? true);
  const [notes, setNotes] = useState(service?.notes ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setErr(null);
    const body: Record<string, unknown> = {
      name: name.trim(), category: category.trim() || null, duration_minutes: duration ? Number(duration) : null,
      price: price ? Number(price.replace(",", ".")) : null, is_addon: addon, enabled, notes,
    };
    if (family.trim()) body.family = family.trim();
    if (!addon) {
      if (reminder && days) body.interval_days = Number(days);
      else if (!reminder) body.interval_days = null;
      // a new service with a reminder but no days: the API starts from our rule and shows it as a suggestion
    }
    try {
      await api(service ? `/services/${service.id}` : "/services", { method: service ? "PUT" : "POST", body: JSON.stringify(body) });
      toast(service ? t("Service saved") : t("Service added"));
      onSaved();
    } catch (x) { setErr(x instanceof Error ? x.message : t("Could not save")); }
    finally { setBusy(false); }
  };
  const remove = async () => {
    if (!service || !window.confirm(service.visits ? t("Clients have visits for this service, so it will be switched off instead of removed. Continue?") : t("Remove {name}?", { name: service.name }))) return;
    setBusy(true);
    try { await api(`/services/${service.id}`, { method: "DELETE" }); toast(service.visits ? t("Service switched off") : t("Service removed")); onSaved(); }
    catch (x) { setErr(x instanceof Error ? x.message : t("Could not save")); setBusy(false); }
  };

  return (
    <Modal wide title={service ? t("Edit service") : t("Add service")} sub={service?.visits ? t("{n} visits in your imported files", { n: service.visits }) : undefined} onClose={onClose}>
      <form onSubmit={save} className="svc__form">
        <label className="field">{t("Service name")} *
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} required maxLength={300} autoFocus={!service} placeholder={t("For example: Hydrafacial 45 min")} />
          {service && <span className="table__sub">{t("Visits in your files are matched by the name the service was first saved under.")}</span>}
        </label>
        <div className="svc__grid">
          <label className="field">{t("Category")}
            <input className="input" value={category} onChange={(e) => setCategory(e.target.value)} maxLength={300} placeholder={t("For example: Facials")} />
          </label>
          <label className="field">{t("Duration (minutes)")}
            <input className="input" type="number" min={1} max={1440} value={duration} onChange={(e) => setDuration(e.target.value)} />
          </label>
          <label className="field">{t("Price")}
            <input className="input" inputMode="decimal" value={price} onChange={(e) => setPrice(e.target.value)} placeholder="0.00" />
          </label>
        </div>

        <fieldset className="svc__fieldset">
          <legend>{t("When should the client come back?")}</legend>
          <label className="upload__consent">
            <input type="checkbox" checked={addon} onChange={(e) => setAddon(e.target.checked)} />
            <span>{t("Add-on: only sold with another service (an option, an extra). It never gets a reminder of its own.")}</span>
          </label>
          {!addon && (
            <>
              <label className="upload__consent">
                <input type="checkbox" checked={reminder} onChange={(e) => setReminder(e.target.checked)} />
                <span>{t("Remind the client to rebook")}</span>
              </label>
              {reminder && (
                <div className="svc__grid">
                  <label className="field">{t("Rebook after (days)")}
                    <input className="input" type="number" min={1} max={730} value={days} onChange={(e) => setDays(e.target.value)}
                      placeholder={service ? "" : t("Leave empty for our suggestion")} required={!!service} />
                    <span className="table__sub">{t("Days after a visit when the next session is due. Nurture's reminders and calls are planned from this date.")}</span>
                  </label>
                  <label className="field">{t("Reminder group")}
                    <input className="input" list="svc-groups" value={family} onChange={(e) => setFamily(e.target.value)} maxLength={200} placeholder={t("Same as the name")} />
                    <datalist id="svc-groups">{groups.map((g) => <option key={g} value={g} />)}</datalist>
                    <span className="table__sub">{t("Services in one group share one cycle: a client who has any of them is reminded once, counted from the latest.")}</span>
                  </label>
                </div>
              )}
            </>
          )}
        </fieldset>

        <label className="field">{t("Notes for your team")}
          <textarea className="input" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={1000}
            placeholder={t("For example: book a 15 minute consultation first")} />
          <span className="table__sub">{t("Only your team sees this. It is never sent to a client or to the AI.")}</span>
        </label>
        <label className="upload__consent">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          <span>{t("Active: used by Nurture and offered in message templates")}</span>
        </label>
        {err && <div className="form-error" role="alert">{err}</div>}
        <div className="modal__actions">
          {service && <button type="button" className="conn__btn svc__remove" onClick={remove} disabled={busy}>{t("Remove")}</button>}
          <button type="button" className="conn__btn" onClick={onClose} disabled={busy}>{t("Cancel")}</button>
          <button className="conn__btn conn__btn--primary" disabled={busy || !name.trim()}>{busy ? t("Saving…") : t("Save")}</button>
        </div>
      </form>
    </Modal>
  );
}

function UploadModal({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { t, ts } = useT();
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [result, setResult] = useState<UploadResult | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setBusy(true); setErr(null);
    const fd = new FormData();
    fd.append("file", file);
    try { setResult(await api<UploadResult>("/services/import", { method: "POST", body: fd })); onDone(); }
    catch (x) { setErr(x instanceof Error ? ts(x.message) : t("Upload failed")); }
    finally { setBusy(false); }
  };
  return (
    <Modal wide title={t("Upload services file")} sub={t("CSV or Excel: your price list, our template, or a visits export from your booking software. Columns are found by their names, in French or English.")} onClose={onClose}>
      {result ? (
        <div aria-live="polite">
          <div className="upload__done"><i className="ti ti-circle-check" aria-hidden="true" /> {t("Services saved")}</div>
          <div className="imp__result">
            <Metric label={t("Services in the file")} value={String(result.services)} />
            <Metric label={t("New")} value={String(result.new_services)} />
            <Metric label={t("Updated")} value={String(result.updated_services)} />
            <Metric label={t("Kept as you set them")} value={String(result.kept_services)} />
          </div>
          <ul className="imp__facts">
            <li>{result.kind === "visits" ? t("Read from the visits in '{sheet}': service, category, duration and price. No client was saved.", { sheet: result.sheet }) : t("Read from '{sheet}'.", { sheet: result.sheet })}</li>
            {result.ai_intervals > 0 && <li>{t("The AI suggested the rebooking days of {n} services from their names. Check them in the list.", { n: result.ai_intervals })}</li>}
          </ul>
          {result.problems.length > 0 && <details className="imp__skipped" open><summary>{t("Rows not saved")}</summary><ul>{result.problems.map((p) => <li key={p}>{ts(p)}</li>)}</ul></details>}
          <div className="modal__actions"><button className="conn__btn conn__btn--primary" onClick={onClose}>{t("Done")}</button></div>
        </div>
      ) : (
        <form onSubmit={submit}>
          <label className="field">{t("CSV or Excel file")}
            <input className="input" type="file" required accept=".xlsx,.xlsm,.csv,.tsv,.txt,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          <p className="table__sub">{t("Columns we read: service name (required), category, duration, price, rebook after (days), reminder group, add-on, active.")} <a href="/api/services/template.csv">{t("Download the template")}</a></p>
          <p className="table__sub">{t("Services you changed by hand keep your values: a file only fills what is empty.")}</p>
          {err && <div className="form-error" role="alert">{err}</div>}
          <div className="modal__actions">
            <button type="button" className="conn__btn" onClick={onClose} disabled={busy}>{t("Cancel")}</button>
            <button className="conn__btn conn__btn--primary" disabled={busy || !file}>{busy ? t("Uploading…") : t("Upload")}</button>
          </div>
        </form>
      )}
    </Modal>
  );
}
