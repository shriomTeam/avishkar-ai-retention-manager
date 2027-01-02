"use client";
import { useMedicineGuard } from "@/components/medicine";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, money, post } from "@/lib/api";
import { useToast } from "@/components/toast";
import { Loading } from "@/components/ui";
import { useT } from "@/lib/i18n";

type Channel = "email" | "sms" | "whatsapp";
type WaMessage = { id: string; body: string };
type Row = { id: string; name: string; email: string; phone: string; can: Channel[]; last_visit: string | null; days: number | null; spend: number; excluded: string | null };
type Page = { total: number; eligible: number; excluded: Record<string, number>; rows: Row[]; whatsapp: { connected: boolean; messages: WaMessage[] } };
type Preview = {
  recipients: number; excluded: Record<string, number>; selected: number; whatsapp_over_limit: boolean; errors: string[]; setup_problem: string | null; max_recipients: number;
  by_channel: Record<string, { recipients: number; excluded: Record<string, number> }>;
  sample: { patient: { id: string; name: string; email: string; phone: string | null; excluded: string | null }; subject: string | null; text: string | null; html: string | null; sms: string | null; whatsapp: { name: string; phone: string; text: string } | null } | null;
};
type Status = { id: string; recipients: number; excluded: Record<string, number>; waiting: number; sent: number; failed: number; blocked: number; total: number;
  blocked_reasons: Record<string, number>; failed_reasons: Record<string, number>; next_send_at: string | null; finished: boolean };
type Step = "who" | "write" | "confirm" | "progress";

const PAGE = 100;

export function CampaignWizard({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const { t, tn, ts } = useT();
  const toast = useToast();
  const { guard: askMedicine, dialog: medicineDialog } = useMedicineGuard();
  const [step, setStep] = useState<Step>("who");
  // How the campaign goes out: email, text message, WhatsApp or several. At least one stays ticked.
  const [useEmail, setUseEmail] = useState(true);
  const [useSms, setUseSms] = useState(false);
  const [useWa, setUseWa] = useState(false);
  const [waId, setWaId] = useState<string | null>(null); // an approved message: WhatsApp takes no other words
  const channels: Channel[] = [...(useEmail ? ["email" as const] : []), ...(useSms ? ["sms" as const] : []), ...(useWa ? ["whatsapp" as const] : [])];
  const chanKey = channels.join(",");

  // ----- who -----
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<Page | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [all, setAll] = useState(false);          // every dormant patient matching `allSearch`, not just this page
  const [allSearch, setAllSearch] = useState("");
  const [ids, setIds] = useState<Set<string>>(new Set());
  const [off, setOff] = useState<Set<string>>(new Set()); // deselected while `all` is on

  useEffect(() => { const h = setTimeout(() => { setQ(search.trim()); setOffset(0); }, 300); return () => clearTimeout(h); }, [search]);
  useEffect(() => {
    let live = true;
    setErr(null);
    api<Page>(`/bulk-email/dormant?offset=${offset}&limit=${PAGE}&channels=${chanKey}${useWa && waId ? `&whatsapp_template_id=${waId}` : ""}${q ? `&search=${encodeURIComponent(q)}` : ""}`)
      .then((d) => live && setPage(d)).catch((e) => live && setErr(e instanceof Error ? e.message : t("Something went wrong")));
    return () => { live = false; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, offset, chanKey, waId]);

  const reasonLabel = (r: string) => ({
    unsubscribed: t("Unsubscribed"), no_consent: t("Has not opted in to marketing messages"), no_email: t("No valid email address"), no_phone: t("No phone number"),
    skipped: t("Skipped by your team"), future_booking: t("Already has an upcoming booking"), contacted_recently: t("Contacted in the last 7 days"),
    do_not_contact: t("Marked as do not contact"),
    us_number: t("US number: WhatsApp does not deliver marketing there"), offers_stopped: t("Turned off offers in WhatsApp"),
    other_group: t("The message is for a different group of patients"), missing_details: t("A detail the message needs is missing"),
    already_received: t("Already had this message"),
    shared_number: t("Shares a phone number with a patient who gets the message"),
  } as Record<string, string>)[r] ?? r;
  // Why the send path stopped a message, in the codes it records.
  const blockedLabel = (r: string) => ({
    no_whatsapp_consent: t("No WhatsApp consent"), whatsapp_not_connected: t("WhatsApp was not connected"),
    whatsapp_needs_reconnect: t("WhatsApp has to be connected again"), whatsapp_offers_stopped: t("Turned off offers in WhatsApp"),
    template_retired: t("The message is no longer approved"), frequency_limit: t("Weekly message limit reached"),
  } as Record<string, string>)[r] ?? ts(r);
  const channelName = (c: Channel) => ({ email: t("Emails"), sms: t("Text messages"), whatsapp: "WhatsApp" })[c];
  const wa = page?.whatsapp;
  const waMessage = wa?.messages.find((m) => m.id === waId) ?? null;

  const isOn = (id: string) => (all ? !off.has(id) : ids.has(id));
  const toggle = (id: string) => {
    const flip = (s: Set<string>) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; };
    if (all) setOff(flip); else setIds(flip);
  };
  const selectAll = () => { setAll(true); setAllSearch(q); setOff(new Set()); setIds(new Set()); };
  const clear = () => { setAll(false); setOff(new Set()); setIds(new Set()); };
  // "Select all" reflects the whole matching list, so it only holds while the search is the one it was made with.
  const allCount = all && page && allSearch === q ? page.total - off.size : null;
  const selectedCount = all ? (allCount ?? 0) : ids.size;
  const selection = useMemo(() => all
    ? { all: true, search: allSearch || null, ids: [], deselected: [...off] }
    : { all: false, search: null, ids: [...ids], deselected: [] }, [all, allSearch, off, ids]);

  // ----- write -----
  const [subject, setSubject] = useState("");
  const [smsBody, setSmsBody] = useState("");
  const [body, setBody] = useState("");
  const [isHtml, setIsHtml] = useState(false);
  const [sampleId, setSampleId] = useState<string | null>(null);
  const [prev, setPrev] = useState<Preview | null>(null);
  const [prevBusy, setPrevBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [sendErr, setSendErr] = useState<string | null>(null);
  const template = { subject, body, is_html: isHtml, sms_body: smsBody, whatsapp_template_id: useWa ? waId : null };
  const writtenOk = (!useEmail || (subject.trim() && body.trim())) && (!useSms || smsBody.trim()) && (!useWa || !!waId);

  const loadPreview = async (sample = sampleId) => {
    setPrevBusy(true);
    try { setPrev(await post<Preview>("/bulk-email/preview", { template, selection, sample_patient_id: sample, channels })); }
    catch (e) { toast(e instanceof Error ? e.message : t("Something went wrong"), true); }
    finally { setPrevBusy(false); }
  };
  // The preview follows what is typed, after a short pause.
  useEffect(() => {
    if (step !== "write") return;
    const h = setTimeout(() => { void loadPreview(); }, 500);
    return () => clearTimeout(h);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, subject, body, smsBody, isHtml, sampleId, chanKey, waId]);

  const readFile = async (f: File | undefined) => {
    if (!f) return;
    if (f.size > 250_000) { toast(t("That file is too large."), true); return; }
    const text = await f.text();
    const html = /\.html?$/i.test(f.name) || f.type === "text/html";
    if (!/\.(txt|html?)$/i.test(f.name) && !f.type.startsWith("text/")) { toast(t("Upload a .txt or .html file."), true); return; }
    setBody(text); setIsHtml(html);
    const m = html ? text.match(/<title[^>]*>([^<]*)<\/title>/i) : null;
    if (m && !subject.trim()) setSubject(m[1].trim());
  };

  const sendTest = async () => {
    setBusy(true);
    try { const r = await post<{ sent_to: string }>("/bulk-email/test", { template, selection, sample_patient_id: sampleId, channels: ["email"] }); toast(t("Test email sent to {email}", { email: r.sent_to })); }
    catch (e) { toast(e instanceof Error ? e.message : t("Could not send the test"), true); }
    finally { setBusy(false); }
  };

  // ----- confirm and send -----
  const requestId = useRef<string>("");
  const goConfirm = async () => {
    setSendErr(null);
    await loadPreview();
    requestId.current = crypto.randomUUID();   // made once per confirm screen: a double click or a retry is the same request
    setStep("confirm");
  };
  const [status, setStatus] = useState<Status | null>(null);
  const sending = useRef(false);
  const send = async () => {
    if (sending.current || !prev) return;
    sending.current = true; setBusy(true); setSendErr(null);
    try {
      const s = await askMedicine((confirm_medicine) => post<Status>("/bulk-email/send", { request_id: requestId.current, template, selection, expected_recipients: prev.recipients, channels, confirm_medicine }));
      setStatus(s); setStep("progress"); onDone();
    } catch (e) {
      setSendErr(e instanceof Error ? e.message : t("Could not send"));
      if (e instanceof Error && /changed since/i.test(e.message)) { requestId.current = crypto.randomUUID(); await loadPreview(); }
    } finally { sending.current = false; setBusy(false); }
  };
  useEffect(() => {
    if (step !== "progress" || !status || status.finished) return;
    const h = setInterval(async () => {
      try { setStatus(await api<Status>(`/bulk-email/campaigns/${status.id}`)); } catch { /* try again on the next tick */ }
    }, 3000);
    return () => clearInterval(h);
  }, [step, status]);

  const excludedTotal = (m: Record<string, number>) => Object.values(m).reduce((a, b) => a + b, 0);
  const canWrite = selectedCount > 0;
  const titles: Record<Step, string> = { who: t("Start a campaign"), write: t("Write the message"), confirm: t("Ready to send?"), progress: t("Sending") };
  const stepNo = { who: 1, write: 2, confirm: 3, progress: 4 }[step];
  const guard = () => { if (step === "progress" || !busy) onClose(); };

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && guard()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={titles[step]} style={{ maxWidth: 880, width: "min(880px, 94vw)" }}>
        <div style={{ fontSize: 12, color: "var(--av-text-muted)" }}>{t("Step {n} of 4", { n: stepNo })}</div>
        <h2>{titles[step]}</h2>

        {step === "who" && (
          <>
            <div className="sub" style={{ marginBottom: 8 }}>{t("Dormant patients only. Anyone who has not agreed to receive messages on a channel, has unsubscribed or has no valid address for it is left out of that channel automatically.")}</div>
            <fieldset style={{ border: 0, padding: 0, margin: "12px 0 0", display: "flex", gap: 20, alignItems: "center", flexWrap: "wrap" }}>
              <legend style={{ fontSize: 12, fontWeight: 600, textTransform: "uppercase", letterSpacing: ".04em", color: "var(--av-text-muted)", padding: 0, marginBottom: 6 }}>{t("Send by")}</legend>
              <label style={{ display: "flex", gap: 8, alignItems: "center", cursor: "pointer" }}>
                <input type="checkbox" checked={useEmail} disabled={useEmail && channels.length === 1} onChange={(e) => setUseEmail(e.target.checked)} /> {t("Email")}
              </label>
              <label style={{ display: "flex", gap: 8, alignItems: "center", cursor: "pointer" }}>
                <input type="checkbox" checked={useSms} disabled={useSms && channels.length === 1} onChange={(e) => setUseSms(e.target.checked)} /> {t("Text message")}
              </label>
              {(useWa || wa?.connected) && (
                <label style={{ display: "flex", gap: 8, alignItems: "center", cursor: "pointer" }}>
                  <input type="checkbox" checked={useWa} disabled={useWa ? channels.length === 1 : !wa?.messages.length}
                    onChange={(e) => { setUseWa(e.target.checked); setWaId(e.target.checked ? wa?.messages[0]?.id ?? null : null); }} /> WhatsApp
                </label>
              )}
            </fieldset>
            {wa?.connected && wa.messages.length === 0 && (
              <div style={{ fontSize: 13, color: "var(--av-text-muted)", marginTop: 6 }}>{t("WhatsApp: no win-back message has been approved by Meta yet.")}</div>
            )}
            {useWa && wa && (
              <label className="field">{t("WhatsApp message (approved by Meta)")}
                <select className="input" value={waId ?? ""} onChange={(e) => setWaId(e.target.value)}>
                  {wa.messages.map((m) => <option key={m.id} value={m.id}>{m.body.length > 110 ? `${m.body.slice(0, 110)}…` : m.body}</option>)}
                </select>
              </label>
            )}
            <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 12 }}>
              <input className="input" style={{ maxWidth: 280, marginTop: 0 }} placeholder={t("Search by name, email or phone")} value={search} onChange={(e) => setSearch(e.target.value)} aria-label={t("Search by name, email or phone")} />
              <button className="conn__btn" onClick={selectAll} disabled={!page || page.total === 0}>{t("Select all {n}", { n: page?.total ?? 0 })}</button>
              <button className="conn__btn" onClick={clear} disabled={selectedCount === 0}>{t("Clear")}</button>
              <strong style={{ marginLeft: "auto" }}>{tn(selectedCount, "{n} patient selected", "{n} patients selected", { n: selectedCount })}</strong>
            </div>
            {page && <div style={{ fontSize: 13, color: "var(--av-text-muted)", marginTop: 8 }}>
              {t("{n} dormant patients match.", { n: page.total })} {t("{n} of the whole list can be reached now.", { n: page.eligible })}
              {Object.entries(page.excluded).map(([r, n]) => ` · ${reasonLabel(r)}: ${n}`).join("")}
            </div>}
            {err ? <div className="form-error" role="alert">{err}</div> : !page ? <div style={{ marginTop: 12 }}><Loading rows={3} height={40} /></div> : page.rows.length === 0 ? (
              <p style={{ marginTop: 16 }}>{t("No dormant patients match.")}</p>
            ) : (
              <div className="table-wrap" style={{ maxHeight: "46vh", overflowY: "auto", marginTop: 12 }}>
                <table className="table">
                  <thead><tr><th style={{ width: 32 }}></th><th>{t("Patient")}</th>{useEmail && <th>{t("Email")}</th>}{(useSms || useWa) && <th>{t("Phone")}</th>}<th>{t("Last visit")}</th><th>{t("Spend")}</th><th></th></tr></thead>
                  <tbody>
                    {page.rows.map((r) => (
                      <tr key={r.id} style={r.excluded ? { opacity: 0.6 } : undefined}>
                        <td><input type="checkbox" checked={isOn(r.id)} onChange={() => toggle(r.id)} aria-label={r.name} /></td>
                        <td><div className="table__name">{r.name}</div></td>
                        {useEmail && <td style={{ fontSize: 13 }}>{r.email || "–"}</td>}
                        {(useSms || useWa) && <td style={{ fontSize: 13 }}>{r.phone || "–"}</td>}
                        <td style={{ color: "var(--av-text-muted)" }}>{r.last_visit ?? "–"}</td>
                        <td>{money(r.spend)}</td>
                        <td style={{ fontSize: 12, color: "var(--av-text-muted)", whiteSpace: "nowrap" }}>{r.excluded ? reasonLabel(r.excluded) : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {page && page.total > PAGE && (
              <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 8, fontSize: 13 }}>
                <button className="conn__btn" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>{t("Previous")}</button>
                <span>{offset + 1}–{Math.min(offset + PAGE, page.total)} / {page.total}</span>
                <button className="conn__btn" disabled={offset + PAGE >= page.total} onClick={() => setOffset(offset + PAGE)}>{t("Next")}</button>
              </div>
            )}
            <div className="modal__actions">
              <button className="conn__btn" onClick={onClose}>{t("Cancel")}</button>
              <button className="conn__btn conn__btn--primary" disabled={!canWrite} onClick={() => setStep("write")}>{t("Next: write the message")}</button>
            </div>
          </>
        )}

        {step === "write" && (
          <>
            <div style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) minmax(0,1fr)", gap: 20, marginTop: 8 }}>
              <div>
                {useEmail && <>
                <label className="field">{t("Subject")}
                  <input className="input" value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={500} />
                </label>
                <label className="field">{isHtml ? t("Body (HTML)") : t("Body")}
                  <textarea className="input" rows={12} value={body} onChange={(e) => setBody(e.target.value)} style={{ fontFamily: isHtml ? "monospace" : undefined }} />
                </label>
                <div style={{ display: "flex", gap: 12, alignItems: "center", marginTop: 8, flexWrap: "wrap", fontSize: 13 }}>
                  <label className="conn__btn" style={{ cursor: "pointer" }}>
                    {t("Upload .txt or .html")}
                    <input type="file" accept=".txt,.html,.htm,text/plain,text/html" hidden onChange={(e) => { void readFile(e.target.files?.[0]); e.target.value = ""; }} />
                  </label>
                  <label><input type="checkbox" checked={isHtml} onChange={(e) => setIsHtml(e.target.checked)} /> {t("The body is HTML")}</label>
                </div>
                </>}
                {useSms && (
                  <label className="field">{t("Text message")}
                    <textarea className="input" rows={4} value={smsBody} maxLength={400} onChange={(e) => setSmsBody(e.target.value)} />
                    <span style={{ fontSize: 12, color: "var(--av-text-muted)", textTransform: "none", letterSpacing: 0 }}>{smsBody.length} / 400 · {t("The line asking patients to reply STOP to opt out is added for you.")}</span>
                  </label>
                )}
                {useWa && (
                  <div className="field">{t("WhatsApp message (approved by Meta)")}
                    <pre style={{ whiteSpace: "pre-wrap", font: "inherit", fontSize: 13, margin: "6px 0 0", textTransform: "none", letterSpacing: 0 }}>{waMessage?.body}</pre>
                    <span style={{ fontSize: 12, color: "var(--av-text-muted)", textTransform: "none", letterSpacing: 0 }}>{t("WhatsApp only allows the wording Meta approved, so it cannot be changed here. Go back to choose another.")}</span>
                  </div>
                )}
                {(useEmail || useSms) && <p style={{ fontSize: 12, color: "var(--av-text-muted)" }}>
                  {t("You can use {first_name} and {clinic_name}. Nothing else in curly braces is allowed. If a patient has no first name, the greeting is neutral. The unsubscribe link and your clinic address are added to every email for you.")}
                </p>}
              </div>
              <div>
                <div style={{ fontSize: 12, fontWeight: 600, textTransform: "uppercase", letterSpacing: ".04em", color: "var(--av-text-muted)" }}>{t("Preview")}</div>
                {prevBusy && !prev ? <Loading rows={1} height={120} /> : prev?.errors.length ? (
                  <div className="form-error" role="alert">{prev.errors.map((e, i) => <div key={i}>{ts(e)}</div>)}</div>
                ) : prev?.sample ? (
                  <div style={{ display: "grid", gap: 10, marginTop: 6 }}>
                    {prev.sample.subject !== null && (
                      <div style={{ border: "1px solid var(--av-border)", borderRadius: 8, padding: 12 }}>
                        <div style={{ fontSize: 12, color: "var(--av-text-muted)" }}>{t("Email to: {name}", { name: prev.sample.patient.name })} · {prev.sample.patient.email || t("no email")}</div>
                        <div style={{ fontWeight: 600, margin: "6px 0" }}>{prev.sample.subject}</div>
                        {prev.sample.html
                          ? <iframe title={t("Preview")} sandbox="" srcDoc={prev.sample.html} style={{ width: "100%", height: 240, border: "none", background: "#fff" }} />
                          : <pre style={{ whiteSpace: "pre-wrap", font: "inherit", fontSize: 13, margin: 0, maxHeight: 240, overflowY: "auto" }}>{prev.sample.text}</pre>}
                      </div>
                    )}
                    {prev.sample.sms && (
                      <div style={{ border: "1px solid var(--av-border)", borderRadius: 8, padding: 12 }}>
                        <div style={{ fontSize: 12, color: "var(--av-text-muted)" }}>{t("Text to: {name}", { name: prev.sample.patient.name })} · {prev.sample.patient.phone || t("no phone")}</div>
                        <pre style={{ whiteSpace: "pre-wrap", font: "inherit", fontSize: 13, margin: "6px 0 0" }}>{prev.sample.sms}</pre>
                      </div>
                    )}
                    {prev.sample.whatsapp && (
                      <div style={{ border: "1px solid var(--av-border)", borderRadius: 8, padding: 12 }}>
                        <div style={{ fontSize: 12, color: "var(--av-text-muted)" }}>{t("WhatsApp to: {name}", { name: prev.sample.whatsapp.name })} · {prev.sample.whatsapp.phone}</div>
                        <pre style={{ whiteSpace: "pre-wrap", font: "inherit", fontSize: 13, margin: "6px 0 0" }}>{prev.sample.whatsapp.text}</pre>
                      </div>
                    )}
                  </div>
                ) : <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>{t("Write your message to see a preview.")}</p>}
                {prev?.sample && selectedCount > 1 && (
                  <button className="conn__btn" style={{ marginTop: 8 }} onClick={() => setSampleId(pickAnother(page, prev.sample!.patient.id))}>{t("Preview another patient")}</button>
                )}
                {prev?.setup_problem && <div className="form-error" role="alert">{ts(prev.setup_problem)}</div>}
              </div>
            </div>
            <div className="modal__actions">
              <button className="conn__btn" onClick={() => setStep("who")}>{t("Back")}</button>
              {useEmail && <button className="conn__btn" disabled={busy || !!prev?.errors.length || !subject.trim() || !body.trim()} onClick={sendTest}>{t("Send test to me")}</button>}
              <button className="conn__btn conn__btn--primary" disabled={busy || prevBusy || !writtenOk || !!prev?.errors.length || !!prev?.setup_problem} onClick={goConfirm}>{t("Next: review")}</button>
            </div>
          </>
        )}

        {step === "confirm" && prev && (
          <>
            <div className="breakdown" style={{ marginTop: 12 }}>
              <div className="breakdown__row"><span className="breakdown__label">{t("Patients who will be contacted")}</span><span className="breakdown__value"><strong>{prev.recipients}</strong></span></div>
              {channels.map((c) => (
                <div key={`c${c}`}>
                  <div className="breakdown__row"><span className="breakdown__label" style={{ paddingLeft: 12 }}>{channelName(c)}</span><span className="breakdown__value">{prev.by_channel?.[c]?.recipients ?? 0}</span></div>
                  {/* Someone reached on one channel can still be skipped on another: say so for each. */}
                  {channels.length > 1 && Object.entries(prev.by_channel?.[c]?.excluded ?? {}).map(([r, n]) => (
                    <div className="breakdown__row" key={r}><span className="breakdown__label" style={{ paddingLeft: 24 }}>{t("Skipped: {reason}", { reason: reasonLabel(r) })}</span><span className="breakdown__value">{n}</span></div>
                  ))}
                </div>
              ))}
              <div className="breakdown__row"><span className="breakdown__label">{t("Left out")}</span><span className="breakdown__value">{excludedTotal(prev.excluded)}</span></div>
              {Object.entries(prev.excluded).map(([r, n]) => (
                <div className="breakdown__row" key={r}><span className="breakdown__label" style={{ paddingLeft: 12 }}>{reasonLabel(r)}</span><span className="breakdown__value">{n}</span></div>
              ))}
              {useEmail && <div className="breakdown__row"><span className="breakdown__label">{t("Subject")}</span><span className="breakdown__value">{subject}</span></div>}
            </div>
            <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
              {t("Messages go out in small batches, and never outside 9am to 9pm clinic time: anything that falls outside waits and sends later. Patients you contact move to Contacted and come back after 14 days if they have not booked.")}
            </p>
            {prev.whatsapp_over_limit && (
              <div className="form-error" role="alert">{t("Meta limits how many people a new WhatsApp account can message in 24 hours, often to 250. You have {n} WhatsApp recipients, so the rest may fail.", { n: prev.by_channel?.whatsapp?.recipients ?? 0 })}</div>
            )}
            {sendErr && <div className="form-error" role="alert">{ts(sendErr)}</div>}
            <div className="modal__actions">
              <button className="conn__btn" disabled={busy} onClick={() => setStep("write")}>{t("Back")}</button>
              <button className="conn__btn conn__btn--primary" disabled={busy || prev.recipients === 0} onClick={send}>
                {busy ? t("Sending…") : tn(prev.recipients, "Send to {n} patient", "Send to {n} patients", { n: prev.recipients })}
              </button>
            </div>
          </>
        )}

        {step === "progress" && status && (
          <>
            <div className="breakdown" style={{ marginTop: 12 }}>
              <div className="breakdown__row"><span className="breakdown__label">{t("Sent")}</span><span className="breakdown__value">{status.sent} / {status.total}</span></div>
              <div className="breakdown__row"><span className="breakdown__label">{t("Waiting to send")}</span><span className="breakdown__value">{status.waiting}</span></div>
              <div className="breakdown__row"><span className="breakdown__label">{t("Failed")}</span><span className="breakdown__value">{status.failed}</span></div>
              <div className="breakdown__row"><span className="breakdown__label">{t("Blocked")}</span><span className="breakdown__value">{status.blocked}</span></div>
              {Object.entries(status.blocked_reasons).map(([r, n]) => (
                <div className="breakdown__row" key={`b${r}`}><span className="breakdown__label" style={{ paddingLeft: 12 }}>{blockedLabel(r)}</span><span className="breakdown__value">{n}</span></div>
              ))}
              {Object.entries(status.failed_reasons).map(([r, n]) => (
                <div className="breakdown__row" key={`f${r}`}><span className="breakdown__label" style={{ paddingLeft: 12 }}>{ts(r)}</span><span className="breakdown__value">{n}</span></div>
              ))}
            </div>
            <p style={{ fontSize: 13, color: "var(--av-text-muted)" }}>
              {status.finished ? t("All done.") : status.next_send_at
                ? t("The next batch goes out around {time}. You can close this window; sending continues.", { time: new Date(status.next_send_at).toLocaleString() })
                : t("Sending. You can close this window; sending continues.")}
            </p>
            <div className="modal__actions"><button className="conn__btn conn__btn--primary" onClick={onClose}>{t("Close")}</button></div>
          </>
        )}
        {medicineDialog}
      </div>
    </div>
  );
}

function pickAnother(page: Page | null, current: string): string | null {
  const rows = (page?.rows ?? []).filter((r) => !r.excluded && r.id !== current);
  return rows.length ? rows[Math.floor(Math.random() * rows.length)].id : null;
}
