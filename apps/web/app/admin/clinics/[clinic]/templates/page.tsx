"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { post, useApi } from "@/lib/api";
import { CATEGORY, type Change, ChangeCard, CHANNEL, type Channel, type Choices, choicesOf, conditions, GENDER, type Language, type Message, MessageCard, type Names, PURPOSES, purposeOf, Steps, TIER, TIME,
  TREATMENT, upper, useBase, usePeople, useReasons, WINDOW } from "@/components/templates";
import { StarterMenu, TreatmentsModal } from "@/components/starter-menu";
import { useToast } from "@/components/toast";
import { Empty, ErrorState, Loading, Modal } from "@/components/ui";
import { useT } from "@/lib/i18n";

type Criteria = { id: string; name: string; purpose: string; segment_key: string; patients: number; messages: { channel: Channel; approved: number; in_review: number }[] };
type Treatment = { code: string; category: string; sensitive: boolean };
type Own = { id: string; name: string };
type Lists = { treatments: Treatment[]; services: (Own & { group: string | null; sensitive: boolean })[]; groups: Own[]; staff: Own[]; genders_known: boolean };
type Overview = Lists & {
  clinic: { id: string; name: string }; changes: Change[];
  criteria: Criteria[]; proposals: { segment_key: string; patients: number }[]; in_review: Message[]; whatsapp_stopped: Message[]; waiting_cards: number;
  language: Language; missing_links: string[]; names: Names;
};
const NEW: Choices = { purpose: "reactivation", treatment: null, category: null, lapse_window: null, visit_tier: null, injector: false,
  service: null, group: null, staff: null, gender: null, spend: null, missed: false, when: null };

export default function TemplatesPage() {
  const { t, tn } = useT();
  const people = usePeople();
  const { failure } = useReasons();
  const base = useBase();
  const { data: d, error, reload } = useApi<Overview>(base);
  const [tab, setTab] = useState<"criteria" | "review" | "feedback">("criteria");
  const [building, setBuilding] = useState<Choices | null>(null);
  const [adding, setAdding] = useState(false);
  const [treatments, setTreatments] = useState(false); // here, so the dialog stays when "Start here" gives way to the list
  const toast = useToast();

  const starters = async () => {
    setAdding(true);
    try {
      const { added } = await post<{ added: number }>(`${base}/starters`);
      toast(added ? tn(added, "{n} starter message added. Read and approve it.", "{n} starter messages added. Read and approve them.") : t("All starter messages are already here."));
      if (added) setTab("review");
      await reload();
    } catch (e) { toast(failure(e), true); }
    setAdding(false);
  };

  return (
    <section className="page page--active" style={{ margin: "0 auto" }}>
      <div className="crumb"><Link href="/admin">{t("Clinics")}</Link><span className="crumb__sep">›</span>{d?.clinic.name ?? "…"}</div>
      <h1 className="h1">{d ? t("Message templates for {clinic}", { clinic: d.clinic.name }) : t("Message templates")}</h1>
      <div className="sub">{t("Only this clinic uses these messages. Choose which patients to write to, add the messages for them, and approve them. Each patient gets the message with the most specific criteria they meet.")}</div>
      <Steps />

      <div className="tpl__bar">
        <div className="chips" style={{ marginBottom: 0 }}>
          <button className={`chip${tab === "criteria" ? " chip--active" : ""}`} aria-pressed={tab === "criteria"} onClick={() => setTab("criteria")}>{t("Criteria")} {d?.criteria.length ?? ""}</button>
          <button className={`chip${tab === "review" ? " chip--active" : ""}`} aria-pressed={tab === "review"} onClick={() => setTab("review")}>{t("Waiting for approval")} {d ? d.in_review.length + d.whatsapp_stopped.length : ""}</button>
          <button className={`chip${tab === "feedback" ? " chip--active" : ""}`} aria-pressed={tab === "feedback"} onClick={() => setTab("feedback")}>{t("Feedback from the clinic")} {d?.changes.length || ""}</button>
        </div>
        {!!d?.criteria.length && (
          <div className="tpl__tools">
            <StarterMenu adding={adding} onBasic={starters} onTreatments={() => setTreatments(true)} />
            <button className="conn__btn conn__btn--primary tpl__primary" onClick={() => setBuilding(NEW)}>+ {t("New criteria")}</button>
          </div>
        )}
      </div>
      {!!d?.waiting_cards && (
        <p className="tpl__waiting" role="status">{tn(d.waiting_cards, "{n} patient card has no message, because no approved one fits.", "{n} patient cards have no message, because no approved one fits.")} {t("They fill in as you approve.")}</p>
      )}

      {error && !d ? <ErrorState message={error} onRetry={reload} /> : !d ? <Loading rows={5} height={76} /> : tab === "criteria" ? (
        <>
          {d.criteria.length === 0 && (
            <div className="card tpl__start">
              <h2 className="h3">{t("Start here")}</h2>
              <p>{t("Patient cards have no message until you approve one. The starter messages are ready-made texts, emails and call scripts for any patient. Read them, change what you like, and approve them.")}</p>
              <div className="tpl__tools">
                <StarterMenu primary adding={adding} onBasic={starters} onTreatments={() => setTreatments(true)} />
                <button className="conn__btn" onClick={() => setBuilding(NEW)}>{t("Create my own criteria")}</button>
              </div>
            </div>
          )}
          {PURPOSES.map((p) => {
            const rows = d.criteria.filter((c) => c.purpose === p.key);
            const ideas = p.key === "reactivation" ? d.proposals : [];
            if (!rows.length && !ideas.length) return null;
            return (
              <section key={p.key} className="crit__group">
                <h2 className="h3">{t(p.label)}</h2>
                <p className="crit__hint">{t(p.hint)}</p>
                {rows.map((c) => <CriteriaRow key={c.id} c={c} names={d.names} />)}
                {ideas.length > 0 && (
                  <div className="crit__ideas">
                    <div className="crit__hint">{t("Larger groups of patients that have no message of their own yet:")}</div>
                    <div className="tpl__rowbtns">
                      {ideas.map((x) => <button key={x.segment_key} className="chip" onClick={() => setBuilding(choicesOf("reactivation", x.segment_key))}>
                        + {conditions(t, x.segment_key, d.names)} ({people(x.patients)})</button>)}
                    </div>
                  </div>
                )}
              </section>
            );
          })}
        </>
      ) : tab === "feedback" ? (
        d.changes.length === 0 ? <Empty title={t("No changes yet")} text={t("When the clinic changes a message before sending it, the reason shows here, and the new text if the clinic chose to share it.")} /> : (
          <>
            <p className="tpl__waiting">{t("The clinic changed these messages before approving them. You see the new text only when the clinic chose to share it.")}</p>
            <div className="notes">{d.changes.map((c) => <ChangeCard key={c.id} c={c} missing={d.missing_links} onChanged={reload} where={<Where m={c.template} id={c.criteria_id} names={d.names} />} />)}</div>
          </>
        )
      ) : d.in_review.length + d.whatsapp_stopped.length === 0 ? <Empty title={t("Nothing to approve")} text={t("New messages wait here until you approve them.")} /> : (
        <div className="notes">
          {d.whatsapp_stopped.map((m) => <MessageCard key={m.id} m={m} missing={d.missing_links} onChanged={reload} where={<Where m={m} id={m.criteria_id} names={d.names} />} />)}
          {d.in_review.map((m) => <MessageCard key={m.id} m={m} missing={d.missing_links} onChanged={reload} where={<Where m={m} id={m.criteria_id} names={d.names} />} />)}
        </div>
      )}
      {treatments && <TreatmentsModal onClose={() => setTreatments(false)} onDrafted={reload} />}
      {building && d && <CriteriaModal start={building} lists={d} onClose={() => setBuilding(null)} />}
    </section>
  );
}

/** What a message is for, above it on the lists that mix criteria. */
function Where({ m, id, names }: { m: Message; id?: string | null; names: Names }) {
  const { t } = useT();
  const base = useBase();
  const who = conditions(t, m.segment_key, names) || t("Any patient");
  return (
    <div style={{ marginBottom: 12 }}>
      <div className="note__name">{purposeOf(t, m.purpose)}</div>
      <div className="note__context">{t(CHANNEL[m.channel])} · {id ? <Link href={`${base}/${id}`}>{who}</Link> : who}</div>
    </div>
  );
}

function CriteriaRow({ c, names }: { c: Criteria; names: Names }) {
  const { t, tn } = useT();
  const base = useBase();
  const people = usePeople();
  const ready = c.messages.reduce((n, m) => n + m.approved, 0), waiting = c.messages.reduce((n, m) => n + m.in_review, 0);
  const desc = conditions(t, c.segment_key, names);
  return (
    <Link href={`${base}/${c.id}`} className="crit">
      <span className="crit__main">
        <span className="crit__name">{c.name || desc || t("Any patient")}</span>
        {(c.name || !desc) && <span className="crit__hint">{desc || t("Everyone without a more specific message")}</span>}
      </span>
      <span className="crit__count">{people(c.patients)}<span className="crit__hint">{t("today")}</span></span>
      <span className="crit__pills">
        {ready > 0 && <span className="crit__pill crit__pill--ok">{tn(ready, "{n} in use", "{n} in use")}</span>}
        {waiting > 0 && <span className="crit__pill crit__pill--wait">{tn(waiting, "{n} to approve", "{n} to approve")}</span>}
        {ready + waiting === 0 && <span className="crit__pill">{t("No message yet")}</span>}
      </span>
      <i className="ti ti-chevron-right" aria-hidden="true" />
    </Link>
  );
}

/** The options of the "Treatment" list: the clinic's own services by its own categories, then our general kinds. */
function TreatmentOptions({ lists: { treatments, services, groups }, group }: { lists: Lists; group: string | null }) {
  const { t } = useT();
  const short = (s: string) => (s.length > 70 ? `${s.slice(0, 68).trimEnd()}…` : s); // exports write whole sentences here
  const loose = services.filter((s) => !s.group);
  const kinds = Object.entries(CATEGORY).filter(([c]) => treatments.some((x) => x.category === c));
  return (
    <>
      <option value="">{t("Any treatment")}</option>
      {groups.map((g) => (
        <optgroup key={g.id} label={short(g.name)}>
          {(g.id === group || services.filter((s) => s.group === g.id).length > 1) && <option value={`g:${g.id}`}>{t("All of “{name}”", { name: short(g.name) })}</option>}
          {services.filter((s) => s.group === g.id).map((s) => <option key={s.id} value={`s:${s.id}`}>{short(s.name)}</option>)}
        </optgroup>
      ))}
      {loose.length > 0 && <optgroup label={t("The clinic's services")}>{loose.map((s) => <option key={s.id} value={`s:${s.id}`}>{short(s.name)}</option>)}</optgroup>}
      <optgroup label={t("General kinds, covering several services")}>
        {kinds.flatMap(([c, name]) => [<option key={c} value={`c:${c}`}>{t(name)}</option>,
          ...treatments.filter((x) => x.category === c).map((x) => <option key={x.code} value={`t:${x.code}`}>{t(TREATMENT[x.code] ?? x.code)}</option>)])}
      </optgroup>
    </>
  );
}

function CriteriaModal({ start, lists, onClose }: { start: Choices; lists: Lists; onClose: () => void }) {
  const { t, tn } = useT();
  const { failure } = useReasons();
  const router = useRouter();
  const base = useBase();
  const [v, setV] = useState(start);
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [match, setMatch] = useState<{ patients: number; exists: string | null } | null>(null);
  useEffect(() => {
    let old = false; // a slow answer for earlier choices must not replace a newer one
    setMatch(null); setError(null);
    const wait = setTimeout(() => post<{ patients: number; exists: string | null }>(`${base}/criteria/preview`, v)
      .then((r) => { if (!old) setMatch(r); }).catch((e) => { if (!old) setError(e); }), 250); // an amount is typed digit by digit
    return () => { old = true; clearTimeout(wait); };
  }, [v, base]);
  const set = (x: Partial<Choices>) => setV({ ...v, ...x });
  const who = v.service ? `s:${v.service}` : v.group ? `g:${v.group}` : v.treatment ? `t:${v.treatment}` : v.category ? `c:${v.category}` : "";
  const of = (kind: string, value: string) => (value.startsWith(`${kind}:`) ? value.slice(2) : null);
  const own = lists.services.filter((s) => (v.service ? s.id === v.service : !!v.group && s.group === v.group));
  const unnamed = own.length ? own.some((s) => s.sensitive) : v.treatment ? lists.treatments.find((x) => x.code === v.treatment)?.sensitive
    : ["injectables", "medical", "other"].includes(v.category ?? "");
  const more = [v.visit_tier, v.staff, v.gender, v.spend, v.when, v.missed, v.injector].filter(Boolean).length;
  const create = async () => {
    setSaving(true); setError(null);
    try { router.push(`${base}/${(await post<{ id: string }>(`${base}/criteria`, { ...v, name })).id}`); }
    catch (e) { setError(e); setSaving(false); }
  };
  return (
    <div className="modal--wide">
      <Modal title={t("New criteria")} sub={t("Which patients should get this message? Leave a choice on “Any” to include everyone.")} onClose={onClose}>
        <label className="field">{t("Why you write")}<select className="input" value={v.purpose}
          onChange={(e) => set({ purpose: e.target.value, ...(e.target.value === "reactivation" ? {} : { lapse_window: null }) })}>
          {PURPOSES.map((p) => <option key={p.key} value={p.key}>{t(p.label)}</option>)}</select></label>
        <label className="field">{t("Treatment")}<select className="input" value={who}
          onChange={(e) => { const x = e.target.value; set({ service: of("s", x), group: of("g", x), treatment: of("t", x), category: of("c", x) }); }}>
          <TreatmentOptions lists={lists} group={v.group} /></select></label>
        {lists.services.length === 0 && <p className="table__sub">{t("The clinic's own services show here once it has imported its visits.")}</p>}
        {v.purpose === "reactivation" && <label className="field">{t("Last visit")}<select className="input" value={v.lapse_window ?? ""} onChange={(e) => set({ lapse_window: e.target.value || null })}>
          <option value="">{t("Any time")}</option>{Object.entries(WINDOW).map(([k, l]) => <option key={k} value={k}>{upper(t(l))}</option>)}</select></label>}
        <h3 className="crit__more">{t("More about the patient")} {more > 0 && <span className="crit__pill crit__pill--ok">{more}</span>}</h3>
        <div className="crit__grid">
          <label className="field">{t("Number of visits")}<select className="input" value={v.visit_tier ?? ""} onChange={(e) => set({ visit_tier: e.target.value || null })}>
            <option value="">{t("Any number")}</option>{Object.entries(TIER).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}</select></label>
          <label className="field">{t("Total spent, at least")}<input className="input" inputMode="numeric" placeholder={t("Any amount")} value={v.spend ?? ""}
            onChange={(e) => set({ spend: Number(e.target.value.replace(/\D/g, "").slice(0, 6)) || null })} /></label>
          <label className="field">{t("Seen by")}<select className="input" value={v.staff ?? (v.injector ? "known" : "")}
            onChange={(e) => set({ staff: ["", "known"].includes(e.target.value) ? null : e.target.value, injector: e.target.value === "known" })}>
            <option value="">{t("Anyone")}</option><option value="known">{t("Anyone, if the name is on file")}</option>
            {lists.staff.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
          <label className="field">{t("Usually comes")}<select className="input" value={v.when ?? ""} onChange={(e) => set({ when: e.target.value || null })}>
            <option value="">{t("Any time")}</option><option value="weekday">{t("Weekdays, before 5 pm")}</option><option value="evening">{t("Weekday evenings")}</option>
            <option value="weekend">{t("Weekend")}</option></select></label>
          <label className="field">{t("Gender")}<select className="input" value={v.gender ?? ""} disabled={!lists.genders_known} onChange={(e) => set({ gender: e.target.value || null })}>
            <option value="">{lists.genders_known ? t("Any") : t("Not in the clinic's client file")}</option>{Object.entries(GENDER).map(([k, l]) => <option key={k} value={k}>{t(l)}</option>)}</select></label>
        </div>
        <label className="upload__consent"><input type="checkbox" checked={v.missed} onChange={(e) => set({ missed: e.target.checked })} />
          <span>{t("Only patients who missed their last appointment")}</span></label>
        <label className="field">{t("Name (optional)")}<input className="input" maxLength={80} value={name} placeholder={t("For this list, for example “Facial regulars”")} onChange={(e) => setName(e.target.value)} /></label>
        {unnamed && <p className="table__sub">{t("This is a medical or unknown treatment. Messages say “treatment”, and the AI is not told which one it is.")}</p>}
        <div className="crit__match" role="status">
          {error ? failure(error) : !match ? t("Counting patients…") : match.exists ? <>{t("These criteria exist already.")} <Link href={`${base}/${match.exists}`}>{t("Open them")}</Link></>
            : <strong>{tn(match.patients, "{n} patient fits today.", "{n} patients fit today.")}</strong>}
        </div>
        <div className="modal__actions">
          <button className="conn__btn" onClick={onClose}>{t("Cancel")}</button>
          <button className="conn__btn conn__btn--primary tpl__primary" disabled={saving || !match || !!match.exists} onClick={create}>{saving ? t("Creating…") : t("Next: add messages")}</button>
        </div>
      </Modal>
    </div>
  );
}
