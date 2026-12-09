"use client";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api, ago, useApi } from "@/lib/api";
import { useToast } from "@/components/toast";
import { useMe } from "@/components/me";
import { ErrorState, Loading, SectionHead } from "@/components/ui";
import { T, locale, tr, useT } from "@/lib/i18n";

type Voice = {
  tones: string[]; formality: number; emoji: "never" | "sometimes"; greeting: string; sign_off: string;
  use_words: string[]; avoid_words: string[]; about: string; difference: string;
  services: { name: string; description: string }[]; answers: { question: string; answer: string }[]; examples: string[];
};
type Record_ = { voice: Voice; version: number; updated_by: string; updated_at: string | null; tones: string[]; max_tones: number; ai_enabled: boolean };
type Scenario = "reactivation" | "review_request" | "reply";
type Preview = { ai: boolean; scenario: Scenario; sms: string; email?: { subject: string; body: string }; patient_message?: string; needs_human?: boolean };

const FORMALITY = ["", T("Very casual"), T("Relaxed"), T("Friendly and professional"), T("Polished"), T("Formal and refined")];
const SMS_FOOTER = " Reply STOP to opt out.";

/** Starting points. Picking one fills the personality and greeting; the clinic's own words stay. */
const STYLES: { key: string; icon: string; title: string; text: string; apply: (clinic: string) => Partial<Voice> }[] = [
  { key: "warm", icon: "ti-heart-handshake", title: T("Warm and personal"), text: T("Like a friend who remembers you."),
    apply: (c) => ({ tones: ["warm", "friendly", "caring"], formality: 2, emoji: "sometimes", greeting: "Hi", sign_off: `Talk soon,\nThe ${c} team` }) },
  { key: "luxury", icon: "ti-diamond", title: T("Luxury and refined"), text: T("Calm, polished, unhurried."),
    apply: (c) => ({ tones: ["luxurious", "calm", "confident"], formality: 4, emoji: "never", greeting: "Hello", sign_off: `With care,\n${c}` }) },
  { key: "clinical", icon: "ti-stethoscope", title: T("Clinical and precise"), text: T("Expert, clear, reassuring."),
    apply: (c) => ({ tones: ["professional", "clinical", "calm"], formality: 5, emoji: "never", greeting: "Dear", sign_off: `Kind regards,\nThe ${c} clinical team` }) },
];

const GUARDRAILS: { icon: string; text: string }[] = [
  { icon: "ti-currency-dollar-off", text: T("Never invents prices, discounts or offers") },
  { icon: "ti-stethoscope-off", text: T("No medical claims or promised results") },
  { icon: "ti-hand-stop", text: T("“Reply STOP to opt out” added to every text") },
  { icon: "ti-clock-shield", text: T("Quiet hours, consent and weekly limits checked by code") },
  { icon: "ti-user-exclamation", text: T("Health, money or upset replies go to a person") },
  { icon: "ti-user-check", text: T("Your team approves messages before they go") },
];

const clean = (v: Voice): Voice => ({
  ...v,
  services: v.services.filter((s) => s.name.trim() || s.description.trim()),
  answers: v.answers.filter((a) => a.question.trim() || a.answer.trim()),
  examples: v.examples.filter((e) => e.trim()),
});

export default function BrandVoicePage() {
  const { t, tx } = useT();
  const { data, error, reload } = useApi<Record_>("/brand-voice");
  const me = useMe();
  const isOwner = me?.user.role === "owner";
  const clinic = me?.tenant.name ?? t("your clinic");
  const toast = useToast();
  const [v, setV] = useState<Voice | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (data) setV(data.voice); }, [data]);

  const dirty = !!v && !!data && JSON.stringify(clean(v)) !== JSON.stringify(data.voice);
  useEffect(() => {  // do not lose a half-written voice by closing the tab
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!v || !data) return <Loading rows={3} height={160} />;

  const set = <K extends keyof Voice>(k: K, val: Voice[K]) => setV({ ...v, [k]: val });

  const save = async () => {
    setBusy(true); setErr(null);
    try {
      const out = await api<Record_>("/brand-voice", { method: "PUT", body: JSON.stringify(clean(v)) });
      setV(out.voice); await reload();
      toast(out.version === data.version ? t("Nothing changed.") : t("Brand voice saved (version {n}). New drafts use it from now on.", { n: out.version }));
    } catch (x) { setErr(x instanceof Error ? x.message : t("Could not save")); }
    setBusy(false);
  };

  return (
    <div className="bv">
      <SectionHead
        title={t("Brand voice")}
        sub={tx("Teach the AI how {clinic} sounds. Every text, email and reply it drafts follows this voice and uses only the facts you give it here. It changes how messages <em>sound</em>, never what is allowed.", { em: (s) => <em>{s}</em> }, { clinic })}
        actions={data.version > 0
          ? <span className="bv-version" title={data.updated_by}><i className="ti ti-history" aria-hidden="true" /> {t("Version {n}", { n: data.version })} · {ago(data.updated_at)}</span>
          : <span className="bv-version bv-version--new"><i className="ti ti-sparkles" aria-hidden="true" /> {t("Not set up yet")}</span>}
      />

      <div className="bv__grid">
        <div className="bv__editor">
          <Strength v={v} />

          {isOwner && (
            <Section icon="ti-wand" title={t("Start from a style")} sub={t("A quick starting point. You can change every part of it below.")}>
              <div className="bv-styles">
                {STYLES.map((s) => (
                  <button key={s.key} type="button" className="bv-style" onClick={() => setV({ ...v, ...s.apply(clinic) })}>
                    <i className={`ti ${s.icon}`} aria-hidden="true" />
                    <span className="bv-style__title">{t(s.title)}</span>
                    <span className="bv-style__text">{t(s.text)}</span>
                  </button>
                ))}
              </div>
            </Section>
          )}

          <Section id="bv-personality" icon="ti-mood-smile" title={t("Personality")} sub={t("Pick up to {n} words that describe how you want patients to feel.", { n: data.max_tones })}>
            <div className="bv-tones" role="group" aria-label={t("Tone")}>
              {data.tones.map((tone) => {
                const on = v.tones.includes(tone);
                const full = !on && v.tones.length >= data.max_tones;
                return (
                  <button key={tone} type="button" className={`chip${on ? " chip--active" : ""}`} aria-pressed={on}
                    disabled={!isOwner || full} onClick={() => set("tones", on ? v.tones.filter((x) => x !== tone) : [...v.tones, tone])}>
                    {on && <i className="ti ti-check" aria-hidden="true" />} {t(tone[0].toUpperCase() + tone.slice(1))}
                  </button>
                );
              })}
            </div>

            <div className="bv-row">
              <label className="bv-label" htmlFor="bv-formality">{t("Formality")}</label>
              <div className="bv-slider">
                <input id="bv-formality" type="range" min={1} max={5} step={1} value={v.formality} disabled={!isOwner}
                  onChange={(e) => set("formality", Number(e.target.value))} aria-valuetext={t(FORMALITY[v.formality])} />
                <div className="bv-slider__ends"><span>{t("Casual")}</span><strong>{t(FORMALITY[v.formality])}</strong><span>{t("Formal")}</span></div>
              </div>
            </div>

            <div className="bv-row">
              <span className="bv-label">{t("Emojis")}</span>
              <div className="bv-seg" role="radiogroup" aria-label={t("Emojis")}>
                {(["never", "sometimes"] as const).map((e) => (
                  <button key={e} type="button" role="radio" aria-checked={v.emoji === e} disabled={!isOwner}
                    className={`bv-seg__item${v.emoji === e ? " bv-seg__item--on" : ""}`} onClick={() => set("emoji", e)}>
                    {e === "never" ? t("Never") : t("Sometimes (one, texts only)")}
                  </button>
                ))}
              </div>
            </div>
          </Section>

          <Section id="bv-greeting" icon="ti-hand-move" title={t("Greeting and sign-off")} sub={t("How every message starts and how emails end.")}>
            <div className="bv-two">
              <label className="field">{t("Greeting")}
                <input className="input" maxLength={30} disabled={!isOwner} value={v.greeting} placeholder="Hi"
                  onChange={(e) => set("greeting", e.target.value)} />
                <span className="bv-hint">{t("Patients see:")} <strong>{(v.greeting.trim() || "Hi").replace(/,$/, "")} Sarah,</strong></span>
              </label>
              <label className="field">{t("Email sign-off")}
                <textarea className="input bv-textarea" rows={2} maxLength={80} disabled={!isOwner} value={v.sign_off}
                  placeholder={`Warmly,\nThe ${clinic} team`} onChange={(e) => set("sign_off", e.target.value)} />
                <span className="bv-hint">{t("Empty: “Warm regards, {clinic}”.", { clinic })}</span>
              </label>
            </div>
          </Section>

          <Section id="bv-words" icon="ti-text-caption" title={t("Words")} sub={t("Your own vocabulary. For example “guests” instead of “patients”, or never “cheap”.")}>
            <div className="bv-two">
              <Tags label={t("Words we love")} tone="use" values={v.use_words} disabled={!isOwner} onChange={(x) => set("use_words", x)} placeholder="glow, guests, self-care…" />
              <Tags label={t("Words we never use")} tone="avoid" values={v.avoid_words} disabled={!isOwner} onChange={(x) => set("avoid_words", x)} placeholder="cheap, deal, Botox…" />
            </div>
          </Section>

          <Section id="bv-knowledge" icon="ti-book-2" title={t("Knowledge base")} sub={t("Facts the AI may use. It never adds facts of its own, so what is here is what patients hear.")}>
            <div className="sec-note bv-note">
              <i className="ti ti-info-circle" aria-hidden="true" />
              <span>{tx("Leave out <b>prices, links and patient details</b>. The AI never quotes prices (your team does), and your booking and review links come from <link>General</link>.", { b: (s) => <strong>{s}</strong>, link: (s) => <Link href="/settings">{s}</Link> })}</span>
            </div>
            <Area label={t("About your clinic")} max={600} value={v.about} disabled={!isOwner} onChange={(x) => set("about", x)}
              placeholder="A boutique med spa in Scottsdale. Natural-looking results, unhurried appointments, the same provider every visit." />
            <Area label={t("What makes you different")} max={400} value={v.difference} disabled={!isOwner} onChange={(x) => set("difference", x)}
              placeholder="Every treatment starts with a free consultation. Most of our team has been here for over five years." />

            <h4 className="bv-sub">{t("Services")} <span>{t("{n} of 12", { n: v.services.length })}</span></h4>
            <ListRows
              items={v.services} max={12} disabled={!isOwner} addText={t("Add a service")} empty={{ name: "", description: "" }}
              onChange={(x) => set("services", x)}
              render={(s, upd) => (<>
                <input className="input" aria-label={t("Service name")} maxLength={80} placeholder="HydraFacial" value={s.name} disabled={!isOwner}
                  onChange={(e) => upd({ ...s, name: e.target.value })} />
                <input className="input" aria-label={t("Description")} maxLength={240} placeholder="A gentle facial for an instant glow, no downtime" value={s.description}
                  disabled={!isOwner} onChange={(e) => upd({ ...s, description: e.target.value })} />
              </>)}
            />

            <h4 className="bv-sub">{t("Approved answers")} <span>{t("{n} of 12", { n: v.answers.length })}</span></h4>
            <p className="bv-hint bv-hint--block">{t("The reply agent uses these when a patient texts a question. Questions about health, money or cancelling always go to a person, whatever is here.")}</p>
            <ListRows
              items={v.answers} max={12} disabled={!isOwner} addText={t("Add an answer")} empty={{ question: "", answer: "" }}
              onChange={(x) => set("answers", x)}
              render={(a, upd) => (<>
                <input className="input" aria-label={t("Question")} maxLength={160} placeholder="Is there parking?" value={a.question} disabled={!isOwner}
                  onChange={(e) => upd({ ...a, question: e.target.value })} />
                <input className="input" aria-label={t("Answer")} maxLength={400} placeholder="Yes, free parking right behind the building." value={a.answer}
                  disabled={!isOwner} onChange={(e) => upd({ ...a, answer: e.target.value })} />
              </>)}
            />
          </Section>

          <Section id="bv-examples" icon="ti-quote" title={t("Example messages")} sub={t("Up to three messages your team wrote that felt just right. The AI copies the feeling, never the facts.")}>
            {v.examples.map((e, i) => (
              <div key={i} className="bv-example">
                <span className="bv-example__num" aria-hidden="true">{i + 1}</span>
                <textarea className="input bv-textarea" rows={3} maxLength={600} disabled={!isOwner} value={e} aria-label={t("Example {n}", { n: i + 1 })}
                  placeholder="Hi Maya, we have missed you! Your skin deserves a little time off. Reply and we will find an hour that suits you."
                  onChange={(x) => set("examples", v.examples.map((y, j) => (j === i ? x.target.value : y)))} />
                {isOwner && <button type="button" className="bv-icon-btn" aria-label={t("Remove example {n}", { n: i + 1 })}
                  onClick={() => set("examples", v.examples.filter((_, j) => j !== i))}><i className="ti ti-x" /></button>}
              </div>
            ))}
            {isOwner && v.examples.length < 3 && (
              <button type="button" className="bv-add" onClick={() => set("examples", [...v.examples, ""])}>
                <i className="ti ti-plus" aria-hidden="true" /> {t("Add an example")}
              </button>
            )}
            <p className="bv-hint bv-hint--block">{t("Replace real patient names with a made-up one before you paste.")}</p>
          </Section>
        </div>

        <aside className="bv__side">
          <PreviewPanel voice={clean(v)} canRun={isOwner} aiOn={data.ai_enabled} clinic={clinic} />
          <div className="bv-guard">
            <div className="bv-guard__title"><i className="ti ti-shield-check" aria-hidden="true" /> {t("Always on, whatever the voice")}</div>
            <ul>{GUARDRAILS.map((g) => <li key={g.text}><i className={`ti ${g.icon}`} aria-hidden="true" />{t(g.text)}</li>)}</ul>
            <Link href="/settings/sending" className="bv-guard__link">{t("Every check before sending")} <i className="ti ti-arrow-right" aria-hidden="true" /></Link>
          </div>
        </aside>
      </div>

      {isOwner && (dirty || err) && (
        <div className="bv-savebar" role="region" aria-label={t("Unsaved changes")}>
          <span className="bv-savebar__text">{err ? <span className="form-error" role="alert">{err}</span> : <><i className="ti ti-pencil" aria-hidden="true" /> {t("Unsaved changes to your brand voice")}</>}</span>
          <button type="button" className="conn__btn" onClick={() => { setV(data.voice); setErr(null); }}>{t("Discard")}</button>
          <button type="button" className="cta-btn" disabled={busy || !dirty} onClick={save}>{busy ? t("Saving…") : t("Save voice")}</button>
        </div>
      )}
      {!isOwner && <p className="bv-hint bv-hint--block" style={{ marginTop: 16 }}>{t("Only owners can change the brand voice.")}</p>}
    </div>
  );
}

function Section({ id, icon, title, sub, children }: { id?: string; icon: string; title: string; sub: string; children: React.ReactNode }) {
  return (
    <section id={id} className="bv-card">
      <div className="bv-card__head">
        <span className="bv-card__icon"><i className={`ti ${icon}`} aria-hidden="true" /></span>
        <div><h3 className="bv-card__title">{title}</h3><p className="bv-card__sub">{sub}</p></div>
      </div>
      {children}
    </section>
  );
}

/** How much the AI has to work with. A fuller voice gives drafts that need fewer edits. */
function Strength({ v }: { v: Voice }) {
  const { t } = useT();
  const items = [
    { id: "bv-personality", text: T("Personality"), ok: v.tones.length > 0 },
    { id: "bv-greeting", text: T("Sign-off"), ok: !!v.sign_off.trim() },
    { id: "bv-knowledge", text: T("About"), ok: !!v.about.trim() },
    { id: "bv-knowledge", text: T("Services"), ok: v.services.some((s) => s.name.trim()) },
    { id: "bv-knowledge", text: T("Answers"), ok: v.answers.some((a) => a.question.trim() && a.answer.trim()) },
    { id: "bv-examples", text: T("Examples"), ok: v.examples.some((e) => e.trim()) },
  ];
  const n = items.filter((i) => i.ok).length;
  const label = n === items.length ? t("Complete") : n >= 4 ? t("Strong") : n >= 2 ? t("Getting there") : t("Just started");
  return (
    <div className="bv-strength">
      <div className="bv-strength__top">
        <div>
          <div className="bv-strength__label">{t("Voice strength")}</div>
          <div className="bv-strength__value">{label} <span>{t("{n} of {total}", { n, total: items.length })}</span></div>
        </div>
        <div className="bv-strength__bar" role="progressbar" aria-valuemin={0} aria-valuemax={items.length} aria-valuenow={n} aria-label={t("Voice strength")}>
          {items.map((i, k) => <span key={k} className={i.ok ? "on" : ""} />)}
        </div>
      </div>
      <div className="bv-strength__items">
        {items.map((i) => (
          <a key={i.text} href={`#${i.id}`} className={`bv-pill${i.ok ? " bv-pill--ok" : ""}`}>
            <i className={`ti ${i.ok ? "ti-circle-check" : "ti-circle-dashed"}`} aria-hidden="true" />{t(i.text)}
          </a>
        ))}
      </div>
    </div>
  );
}

function Area({ label, max, value, onChange, placeholder, disabled }: { label: string; max: number; value: string; onChange: (v: string) => void; placeholder: string; disabled: boolean }) {
  return (
    <label className="field">
      <span className="bv-area__head">{label}<span className={value.length > max * 0.9 ? "bv-count bv-count--near" : "bv-count"}>{value.length}/{max}</span></span>
      <textarea className="input bv-textarea" rows={3} maxLength={max} value={value} placeholder={placeholder} disabled={disabled}
        onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

function Tags({ label, tone, values, onChange, placeholder, disabled }: { label: string; tone: "use" | "avoid"; values: string[]; onChange: (v: string[]) => void; placeholder: string; disabled: boolean }) {
  const { t } = useT();
  const [draft, setDraft] = useState("");
  const add = () => {
    const words = draft.split(",").map((w) => w.trim()).filter(Boolean);
    const next = [...values];
    for (const w of words) if (w.length <= 40 && !next.some((x) => x.toLowerCase() === w.toLowerCase()) && next.length < 15) next.push(w);
    onChange(next); setDraft("");
  };
  return (
    <div className="field">
      {label}
      <div className={`bv-tags bv-tags--${tone}${disabled ? " bv-tags--off" : ""}`}>
        {values.map((w) => (
          <span key={w} className="bv-tag">{w}
            {!disabled && <button type="button" aria-label={t("Remove {word}", { word: w })} onClick={() => onChange(values.filter((x) => x !== w))}><i className="ti ti-x" /></button>}
          </span>
        ))}
        {!disabled && values.length < 15 && (
          <input value={draft} placeholder={values.length ? t("Add…") : placeholder} aria-label={label} maxLength={200}
            onChange={(e) => setDraft(e.target.value)} onBlur={add}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); }
              if (e.key === "Backspace" && !draft && values.length) onChange(values.slice(0, -1));
            }} />
        )}
      </div>
      <span className="bv-hint">{t("Press Enter after each one.")} {values.length}/15</span>
    </div>
  );
}

function ListRows<T>({ items, max, disabled, addText, empty, onChange, render }: {
  items: T[]; max: number; disabled: boolean; addText: string; empty: T; onChange: (v: T[]) => void;
  render: (item: T, update: (v: T) => void) => React.ReactNode;
}) {
  const { t } = useT();
  return (
    <div className="bv-list">
      {items.map((it, i) => (
        <div key={i} className="bv-list__row">
          {render(it, (val) => onChange(items.map((x, j) => (j === i ? val : x))))}
          {!disabled && <button type="button" className="bv-icon-btn" aria-label={t("Remove")} onClick={() => onChange(items.filter((_, j) => j !== i))}><i className="ti ti-x" /></button>}
        </div>
      ))}
      {!disabled && items.length < max && (
        <button type="button" className="bv-add" onClick={() => onChange([...items, empty])}><i className="ti ti-plus" aria-hidden="true" /> {addText}</button>
      )}
    </div>
  );
}

const SCENARIOS: { key: Scenario; text: string }[] = [
  { key: "reactivation", text: T("Win-back") },
  { key: "review_request", text: T("Review request") },
  { key: "reply", text: T("Reply to a text") },
];

function PreviewPanel({ voice, canRun, aiOn, clinic }: { voice: Voice; canRun: boolean; aiOn: boolean; clinic: string }) {
  const { t, tn } = useT();
  const [scenario, setScenario] = useState<Scenario>("reactivation");
  const [channel, setChannel] = useState<"sms" | "email">("sms");
  const [out, setOut] = useState<Preview | null>(null);
  const [usedVoice, setUsedVoice] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const key = useMemo(() => JSON.stringify(voice), [voice]);

  const run = async (sc: Scenario = scenario) => {
    setBusy(true); setErr(null);
    try {
      const r = await api<Preview>("/brand-voice/preview", { method: "POST", body: JSON.stringify({ voice, scenario: sc }) });
      setOut(r); setUsedVoice(key);
    } catch (x) { setErr(x instanceof Error ? x.message : t("Could not write a preview")); }
    setBusy(false);
  };
  useEffect(() => { if (canRun) run(); }, [canRun]);  // eslint-disable-line react-hooks/exhaustive-deps

  const pick = (sc: Scenario) => { setScenario(sc); if (sc === "reply") setChannel("sms"); if (canRun) run(sc); };
  const stale = !!out && usedVoice !== key;
  const sms = out?.sms ?? "";
  const segs = Math.max(1, Math.ceil((sms + SMS_FOOTER).length / 160));

  return (
    <div className="bv-preview">
      <div className="bv-preview__head">
        <div className="bv-preview__title"><i className="ti ti-eye" aria-hidden="true" /> {t("Live preview")}</div>
        {out && <span className={`bv-badge${out.ai ? " bv-badge--ai" : ""}`}>{out.ai ? <><i className="ti ti-sparkles" /> {t("Written by AI")}</> : t("Backup template")}</span>}
      </div>
      <div className="bv-preview__who">{t("Sample patient")} <strong>Sarah</strong> · HydraFacial · {t("last visit 118 days ago · made up, nothing is sent")}</div>

      <div className="bv-seg bv-seg--full" role="tablist" aria-label={t("Situation")}>
        {SCENARIOS.map((s) => (
          <button key={s.key} type="button" role="tab" aria-selected={scenario === s.key}
            className={`bv-seg__item${scenario === s.key ? " bv-seg__item--on" : ""}`} onClick={() => pick(s.key)}>{t(s.text)}</button>
        ))}
      </div>
      {scenario !== "reply" && (
        <div className="bv-channel" role="tablist" aria-label={t("Channel")}>
          {(["sms", "email"] as const).map((c) => (
            <button key={c} type="button" role="tab" aria-selected={channel === c} className={channel === c ? "on" : ""} onClick={() => setChannel(c)}>
              <i className={`ti ${c === "sms" ? "ti-device-mobile" : "ti-mail"}`} aria-hidden="true" /> {c === "sms" ? t("Text") : t("Email")}
            </button>
          ))}
        </div>
      )}

      <div className={`bv-stage${busy ? " bv-stage--busy" : ""}`} aria-live="polite" aria-busy={busy}>
        {!canRun && !out && <div className="bv-empty">{t("Owners can try the voice here before saving it.")}</div>}
        {err && <div className="form-error" role="alert">{err}</div>}
        {out && (channel === "sms" || scenario === "reply") && (
          <div className="bv-phone">
            <div className="bv-phone__bar"><span>{clinic}</span></div>
            <div className="bv-phone__body">
              {out.patient_message && <div className="bv-bubble bv-bubble--in">{out.patient_message}</div>}
              <div className="bv-bubble bv-bubble--out">{sms}<span className="bv-bubble__footer">{SMS_FOOTER}</span></div>
            </div>
            <div className="bv-phone__meta">{t("{n} characters", { n: (sms + SMS_FOOTER).length })} · {tn(segs, "{n} SMS part", "{n} SMS parts")}{out.needs_human ? ` · ${t("would go to a person")}` : ""}</div>
          </div>
        )}
        {out && channel === "email" && scenario !== "reply" && out.email && (
          <div className="bv-mail">
            <div className="bv-mail__row"><span>{t("From")}</span>{clinic}</div>
            <div className="bv-mail__row"><span>{t("Subject")}</span><strong>{out.email.subject}</strong></div>
            <div className="bv-mail__body">{out.email.body}</div>
            <div className="bv-mail__footer">{t("Unsubscribe · {clinic}, your postal address", { clinic })}</div>
          </div>
        )}
      </div>

      {canRun && (
        <button type="button" className={stale ? "cta-btn bv-run" : "conn__btn bv-run"} disabled={busy} onClick={() => run()}>
          <i className={`ti ${busy ? "ti-loader-2 bv-spin" : "ti-refresh"}`} aria-hidden="true" />
          {busy ? ` ${t("Writing…")}` : stale ? ` ${t("Update preview with your changes")}` : ` ${t("Write another version")}`}
        </button>
      )}
      {out && !out.ai && (
        <p className="bv-hint bv-hint--block">
          {aiOn ? t("The AI could not be reached just now, so this is the backup template that staff get when the AI is down. It uses your greeting and sign-off; AI drafts use every part of the voice.") : t("The AI is off in this environment, so this is the backup template that staff get when the AI is down. It uses your greeting and sign-off; AI drafts use every part of the voice.")}
        </p>
      )}
    </div>
  );
}
