"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { ago, post, useApi } from "@/lib/api";
import { CATEGORY, type Change, ChangeCard, CHANNEL, type Channel, conditions, DETAIL, Filled, inUse, LANG, type Language, type Message, MessageCard, type Names, purposeOf, Steps, TIER, TREATMENT, useBase, usePeople,
  useReasons, type Values, WINDOW, WriteModal } from "@/components/templates";
import { useToast } from "@/components/toast";
import { Empty, ErrorState, Loading, Modal } from "@/components/ui";
import { T, useT } from "@/lib/i18n";

type Draft = { subject: string | null; body: string };
type Job = { kept_drafts: Draft[]; id: string; prompt: Record<string, unknown>; model: string; status: string; kept: number; dropped: (Draft & { reasons: string[] })[]; created_by: string; created_at: string };
type Criteria = {
  clinic: { id: string; name: string }; id: string; name: string; purpose: string; segment_key: string; patients: number; messages: Message[]; changes: Change[]; jobs: Job[]; language: Language; missing_links: string[];
  ai_on: boolean; ai_rules: string; max_versions: number; example: Values; names: Names; fallback: boolean; whatsapp: boolean;
};

export default function CriteriaPage() {
  const { t, tn } = useT();
  const { failure } = useReasons();
  const people = usePeople();
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const base = useBase();
  const { data: c, error, reload } = useApi<Criteria>(`${base}/criteria/${id}`);
  const [picked, setPicked] = useState<Channel | null>(null);
  const [example, setExample] = useState(false);
  const [open, setOpen] = useState<"write" | "ai" | "rename" | "archive" | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const toast = useToast();

  if (!c) return <section className="page page--active" style={{ margin: "0 auto" }}>{error ? <ErrorState message={error} onRetry={reload} /> : <Loading rows={4} height={90} />}</section>;

  const channel = picked ?? c.messages.find((m) => m.status === "in_review")?.channel ?? "sms"; // open on what needs work
  const here = c.messages.filter((m) => m.channel === channel);
  const live = here.filter((m) => m.status === "in_review" || m.status === "approved");
  const old = here.filter((m) => m.status === "rejected" || m.status === "retired");
  const full = live.length >= c.max_versions;
  const review = (m: Message) => m.status === "in_review", asked = (m: Message) => m.status === "approved" && !inUse(m);
  const done = c.messages.some(review) ? 2 : c.messages.some(inUse) ? 4 : c.messages.some(asked) ? 3 : 1;
  const channels: Channel[] = ["sms", "email", "whatsapp", "call"];
  const desc = conditions(t, c.segment_key, c.names);

  const rename = async () => {
    setBusy(true);
    try { await post(`${base}/criteria/${id}/rename`, { name }); toast(t("Renamed")); setOpen(null); await reload(); } catch (e) { toast(failure(e), true); }
    setBusy(false);
  };
  const archive = async () => {
    setBusy(true);
    try { await post(`${base}/criteria/${id}/archive`); toast(t("Archived")); router.push(base); } catch (e) { toast(failure(e), true); setBusy(false); }
  };

  return (
    <section className="page page--active" style={{ margin: "0 auto" }}>
      <div className="crumb"><Link href="/admin">{t("Clinics")}</Link><span className="crumb__sep">›</span><Link href={base}>{t("Message templates for {clinic}", { clinic: c.clinic.name })}</Link><span className="crumb__sep">›</span>{purposeOf(t, c.purpose)}</div>
      <div className="tpl__bar" style={{ alignItems: "flex-start" }}>
        <h1 className="h1" style={{ marginBottom: 0 }}>{c.name || desc || t("Any patient")}</h1>
        <div className="tpl__tools">
          <button className="conn__btn" onClick={() => { setName(c.name); setOpen("rename"); }}>{t("Rename")}</button>
          {!c.fallback && <button className="conn__btn" onClick={() => setOpen("archive")}>{t("Archive")}</button>}
        </div>
      </div>
      <div className="sub">{purposeOf(t, c.purpose)} · {desc || t("Everyone without a more specific message")} · <strong>{people(c.patients)}</strong> {t("today")}</div>
      <Steps done={done} />

      <h2 className="h3">{t("Messages for these patients")}</h2>
      <div className="tpl__bar">
        <div className="chips" style={{ marginBottom: 0 }}>
          {channels.map((ch) => {
            const n = (is: (m: Message) => boolean) => c.messages.filter((m) => m.channel === ch && is(m)).length;
            const ok = n(inUse), wait = n(review);
            return <button key={ch} className={`chip${ch === channel ? " chip--active" : ""}`} aria-pressed={ch === channel} onClick={() => setPicked(ch)}>
              {t(CHANNEL[ch])}{ok > 0 && ` · ${tn(ok, "{n} in use", "{n} in use")}`}{wait > 0 && ` · ${tn(wait, "{n} to approve", "{n} to approve")}`}</button>;
          })}
        </div>
      </div>

      {channel === "whatsapp" && <p className="tpl__waiting">{t("A WhatsApp message is approved twice: by you, then by WhatsApp. It is used only after both, and the clinic cannot change its words.")}
        {!c.whatsapp && <> <strong>{t("This clinic has no WhatsApp number yet. You can write and approve messages now. We send them to WhatsApp for approval once a number is connected.")}</strong></>}</p>}

      {channel === "call" && <p className="tpl__waiting">{t("The clinic's staff read this out when they call a patient. It is never sent. Until you approve one, they see our standard call script.")}</p>}

      <div className="make">
          <div className="make__way">
            <div className="make__title"><i className="ti ti-pencil" aria-hidden="true" /> {t("Write it yourself")}</div>
            <p>{t("Type the message and click to put in details such as the first name.")}</p>
            <button className="conn__btn conn__btn--primary tpl__primary" disabled={full} onClick={() => setOpen("write")}>{t("Write a message")}</button>
          </div>
          <div className="make__way">
            <div className="make__title"><i className="ti ti-sparkles" aria-hidden="true" /> {t("Draft with AI")}</div>
            <p>{c.ai_on ? t("The AI gets fixed choices only, such as the kind of treatment. For injectables and other sensitive treatments it does not get the kind. It gets nothing about any patient or the clinic. You approve what it writes.")
              : t("The AI is switched off right now. When it is on, it drafts from fixed choices, never from patient data.")}</p>
            <button className="conn__btn conn__btn--primary tpl__primary" disabled={!c.ai_on || full} onClick={() => setOpen("ai")}>{t("Draft with AI")}</button>
          </div>
      </div>
      {full && <p className="tpl__waiting">{t("There are {n} versions here, which is the most. Stop using one to add another.", { n: c.max_versions })}</p>}

      {live.length === 0 ? <Empty title={channel === "sms" ? t("No text yet") : channel === "email" ? t("No email yet") : channel === "whatsapp" ? t("No WhatsApp message yet") : t("No call script yet")}
        text={c.fallback ? channel === "call" ? t("Until you approve one, staff see our standard call script.") : t("Until you approve one, these patients have no message.") : t("Until you approve one, these patients get the message of wider criteria.")} /> : (
        <>
          <div className="tpl__bar">
            <span className="crit__hint">{live.filter(inUse).length > 1 ? t("With several approved versions, patients are split evenly between them.") : ""}</span>
            <label className="nurture__flag"><input type="checkbox" checked={example} onChange={(e) => setExample(e.target.checked)} /> {t("Show with a made-up patient")}</label>
          </div>
          {([[t("Waiting for approval"), review], [t("Approved by you, not by WhatsApp yet"), asked], [t("In use"), inUse]] as const).map(([title, is]) => {
            const rows = live.filter(is);
            return rows.length > 0 && (
              <div key={title} className="tpl__part">
                <h3 className="tpl__parthead">{title} ({rows.length})</h3>
                <div className="notes">{rows.map((m) => <MessageCard key={m.id} m={m} noNumber={!c.whatsapp} missing={c.missing_links} values={example ? c.example : null} onChanged={reload} />)}</div>
              </div>
            );
          })}
        </>
      )}
      {old.length > 0 && <details className="card tpl__job"><summary>{t("Not used: rejected and older versions ({n})", { n: old.length })}</summary>
        <div className="notes" style={{ marginTop: 14 }}>{old.map((m) => <MessageCard key={m.id} m={m} missing={c.missing_links} onChanged={reload} />)}</div></details>}

      {c.changes.length > 0 && <>
        <h2 className="h3" style={{ marginTop: 32 }}>{t("What the clinic changed")}</h2>
        <p className="crit__hint" style={{ marginBottom: 12 }}>{t("The clinic changed these messages before approving them. You see the new text only when the clinic chose to share it.")}</p>
        <div className="notes">{c.changes.map((x) => <ChangeCard key={x.id} c={x} missing={c.missing_links} onChanged={reload} />)}</div>
      </>}

      {c.jobs.length > 0 && <>
        <h2 className="h3" style={{ marginTop: 32 }}>{t("What the AI was asked")}</h2>
        {c.jobs.map((j) => (
          <details key={j.id} className="card tpl__job">
            <summary>{ago(j.created_at)} · {j.status === "failed" ? t("the AI did not answer") : t("{kept} kept, {dropped} dropped by our checks", { kept: j.kept, dropped: j.dropped.length })}</summary>
            <div className="table__sub" style={{ marginTop: 12 }}>{t("Asked by {who}", { who: j.created_by })} · {j.model}</div>
            <Request job={j} rules={c.ai_rules} open />
            <Checked job={j} />
          </details>
        ))}
      </>}

      {open === "write" && <WriteModal title={t("Write a message")} note={t("You approve it next.")} channel={channel} language={c.language} values={c.example} missing={c.missing_links}
        onClose={() => setOpen(null)} onSave={async (subject, body) => {
          await post(`${base}/criteria/${id}/messages`, { channel, subject, body });
          setPicked(channel); toast(t("Saved. Approve it to use it.")); setOpen(null); await reload();
        }} />}
      {open === "ai" && <DraftModal id={id} channel={channel} language={c.language} left={c.max_versions - live.length} rules={c.ai_rules} noLink={c.missing_links.includes("booking_link")}
        about={`${purposeOf(t, c.purpose)} · ${desc || t("Any patient")}`} onClose={() => setOpen(null)} onDrafted={() => { setPicked(channel); void reload(); }} />}
      {open === "rename" && (
        <Modal title={t("Rename")} sub={t("The clinic does not see the name. The conditions stay the same.")} onClose={() => setOpen(null)}>
          <label className="field">{t("Name")}<input className="input" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} /></label>
          <div className="modal__actions"><button className="conn__btn" onClick={() => setOpen(null)}>{t("Cancel")}</button>
            <button className="conn__btn conn__btn--primary tpl__primary" disabled={busy} onClick={rename}>{t("Save")}</button></div>
        </Modal>
      )}
      {open === "archive" && (
        <Modal title={t("Archive these criteria?")} sub={t("Their messages are not used any more. Cards that hold one, and are not sent yet, get the message of wider criteria.")} onClose={() => setOpen(null)}>
          <div className="modal__actions"><button className="conn__btn" onClick={() => setOpen(null)}>{t("Cancel")}</button>
            <button className="conn__btn conn__btn--primary tpl__primary" disabled={busy} onClick={archive}>{t("Archive")}</button></div>
        </Modal>
      )}
    </section>
  );
}

const ASKED: Record<string, string> = {
  purpose: T("Why you write"), channel: T("Sent as"), language: T("Language"), category: T("Type of treatment"), treatment: T("Treatment"), sensitive: T("Medical or unknown treatment"),
  lapse_window: T("Last visit"), visit_tier: T("Number of visits"), injector_on_record: T("Practitioner on file"), missed_last_visit: T("Missed their last appointment"), slots: T("Places it may leave for details"),
  max_characters: T("Longest text, in characters"), count: T("Versions"),
};
const NAMES: Record<string, Record<string, string>> = { channel: CHANNEL, language: LANG, category: CATEGORY, treatment: TREATMENT, lapse_window: WINDOW, visit_tier: TIER, slots: DETAIL };

/** Everything that is sent to the AI: the choices, and on request the fixed rules. A field without a label still shows. */
function Request({ job, rules, open }: { job: Job; rules: string; open?: boolean }) {
  const { t } = useT();
  const told = (k: string, v: unknown): string => v === null ? t("not told") : v === true ? t("yes") : v === false ? t("no") : Array.isArray(v) ? v.map((x) => told(k, x)).join(", ")
    : k === "purpose" ? purposeOf(t, String(v)) : t(NAMES[k]?.[String(v)] ?? String(v));
  const order = Object.keys(ASKED);
  const rows = Object.entries(job.prompt).sort(([a], [b]) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99));
  return (
    <>
      <details open={open}><summary>{t("Everything the AI was told about this message")}</summary>
        <dl className="tpl__told">{rows.map(([k, v]) => <div key={k}><dt>{ASKED[k] ? t(ASKED[k]) : k}</dt><dd>{told(k, v)}</dd></div>)}</dl></details>
      <p className="table__sub">{t("Kept from the AI: the names of the clinic's services and staff, gender, amounts spent and visit times.")}</p>
      <details><summary>{t("The writing rules it always gets")}</summary><pre className="tpl__prompt">{rules}</pre></details>
    </>
  );
}

/** What came back, one by one, with the result of our checks. */
function Checked({ job }: { job: Job }) {
  const { t } = useT();
  const { reasons } = useReasons();
  return (
    <>
      {job.kept_drafts.map((x, i) => <div key={`k${i}`} className="live__draft"><strong>{t("Passed all checks")}</strong>{x.subject && <div>{t("Subject:")} <Filled text={x.subject} /></div>}<div className="tpl__body"><Filled text={x.body} /></div></div>)}
      {job.dropped.map((x, i) => <div key={`d${i}`} className="live__draft live__draft--dropped"><strong>{t("Dropped: {why}", { why: reasons(x.reasons.join(". ")) })}</strong>{x.subject && <div>{t("Subject:")} {x.subject}</div>}<div className="tpl__body">{x.body}</div></div>)}
    </>
  );
}

type Stage = "todo" | "now" | "done" | "failed";
function LiveStep({ stage, title, children }: { stage: Stage; title: string; children?: React.ReactNode }) {
  const { t } = useT();
  return (
    <li className={`live__step live__step--${stage}`}>
      <span className="live__icon">{stage === "done" ? <i className="ti ti-check" aria-label={t("Done")} /> : stage === "failed" ? <i className="ti ti-x" aria-label={t("Failed")} /> : null}</span>
      <div><strong>{title}</strong>{children}</div>
    </li>
  );
}

/** Ask for drafts and show each step as it really happens: the request is prepared and shown first, then sent. */
function DraftModal({ id, channel, language, left, about, rules, noLink, onClose, onDrafted }: {
  id: string; channel: Channel; language: Language; left: number; about: string; rules: string; noLink: boolean; onClose: () => void; onDrafted: () => void;
}) {
  const { t, tn } = useT();
  const { failure } = useReasons();
  const base = useBase();
  const [count, setCount] = useState(Math.min(2, left));
  const [link, setLink] = useState(false);
  const [at, setAt] = useState<"form" | "preparing" | "asking" | "done">("form");
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const busy = at === "preparing" || at === "asking";
  const run = async () => {
    setError(null); setJob(null); setAt("preparing");
    try {
      const ready = await post<Job>(`${base}/criteria/${id}/generate`, { channel, count, booking_link: link });
      setJob(ready); setAt("asking");
      const result = await post<Job>(`${base}/jobs/${ready.id}/run`);
      setJob(result);
      if (result.status === "failed") setError(t("The AI did not answer. Nothing was saved. Try again later, or write the message yourself."));
      onDrafted();
    } catch (e) { setError(failure(e)); }
    setAt("done");
  };
  const answered = at === "done" && !error && job ? job.kept_drafts.length + job.dropped.length : null;
  const kept = job?.kept_drafts.length ?? 0;
  return (
    <div className="modal--wide">
      <Modal title={t("Draft with AI")} sub={`${t(CHANNEL[channel])} · ${t(LANG[language])}. ${t("You see every step, and what the AI is told.")}`} onClose={() => !busy && onClose()}>
        {at === "form" ? <>
          <label className="field">{t("How many versions")}<select className="input" value={count} onChange={(e) => setCount(Number(e.target.value))}>
            {[1, 2, 3].filter((n) => n <= left).map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
          {channel !== "call" && <label className="upload__consent"><input type="checkbox" checked={link} disabled={noLink} onChange={(e) => setLink(e.target.checked)} />
            <span>{noLink ? t("The clinic has not added a booking link in its Settings.") : t("Leave a place for the booking link")}</span></label>}
        </> : (
          <ol className="live" aria-live="polite">
            <LiveStep stage={job ? "done" : error ? "failed" : "now"} title={t("Read your criteria")}><div className="live__text">{about}</div></LiveStep>
            <LiveStep stage={job ? "done" : "todo"} title={t("Prepare the request, without patient data")}>
              {job && <div className="live__text">{t("It holds only fixed choices. There is no place in it for a name, a phone number, a date or a clinic.")}<Request job={job} rules={rules} /></div>}
            </LiveStep>
            <LiveStep stage={at === "asking" ? "now" : !job ? "todo" : error ? "failed" : "done"}
              title={at === "asking" ? t("The AI is writing…") : answered !== null ? tn(answered, "The AI wrote {n} version", "The AI wrote {n} versions") : t("Ask the AI to write")}>
              {job && <div className="live__text">{t("AI model: {name}", { name: job.model })}</div>}
            </LiveStep>
            <LiveStep stage={answered !== null ? "done" : "todo"} title={t("Check every version with our own rules")}>
              <div className="live__text">{t("Medicine names, prices, promises, unknown details, length, language and near copies.")}</div>
              {answered !== null && job && <Checked job={job} />}
            </LiveStep>
            <LiveStep stage={answered !== null ? "done" : "todo"} title={answered === null ? t("Save for your approval") : kept ? tn(kept, "{n} version saved, waiting for your approval", "{n} versions saved, waiting for your approval") : t("Nothing to approve: no version passed")}>
              <div className="live__text">{t("No patient gets a message before you approve it.")}</div>
            </LiveStep>
          </ol>
        )}
        {error && <div className="form-error" role="alert">{error}</div>}
        <div className="modal__actions">
          {at === "form" ? <button className="conn__btn" onClick={onClose}>{t("Cancel")}</button> : at === "done" && <button className="conn__btn" onClick={() => setAt("form")} disabled={left < 1}>{t("Draft again")}</button>}
          {at === "form" || busy ? <button className="conn__btn conn__btn--primary tpl__primary" disabled={busy} onClick={run}>{busy ? t("Working…") : t("Start")}</button>
            : <button className="conn__btn conn__btn--primary tpl__primary" onClick={onClose}>{kept ? t("Review the drafts") : t("Close")}</button>}
        </div>
      </Modal>
    </div>
  );
}
