"use client";
import { createContext, Fragment, useContext, useEffect, useState, type ReactNode } from "react";
import { fr } from "@/messages/fr";
import { serverText } from "@/lib/servertext";

/* Small i18n layer. The English text is the key: t("Save settings"). French lives in messages/fr.ts.
   A missing French entry shows English, and scripts/check-i18n.mjs fails the build for it. */
export type Lang = "en" | "fr";
export const LANG_COOKIE = "lang";

let current: Lang = "en";  // lets plain helpers (money, ago) read the language without a hook
export const currentLang = () => current;

/* Stored messages (texts, emails, drafts, call scripts) are written in the clinic language. On a French screen the API
   translates what is shown, once, and keeps the result. The stored text never changes. */
const mtCache = new Map<string, string>();
const mtAsked = new Set<string>();
const mtWaiting = new Set<string>();
const mtListeners = new Set<() => void>();
let mtTimer: ReturnType<typeof setTimeout> | undefined;
const MT_MAX_TEXTS = 40, MT_MAX_CHARS = 2000;

async function mtFlush() {
  mtTimer = undefined;
  const keys = [...mtWaiting];
  mtWaiting.clear();
  for (const lang of ["fr", "en"] as const) {  // keys look like "fr:Hello"
    const texts = keys.filter((k) => k.startsWith(lang + ":")).map((k) => k.slice(3));
    for (let i = 0; i < texts.length; i += MT_MAX_TEXTS) {
      try {
        const r = await fetch("/api/translate", { method: "POST", credentials: "same-origin",
          headers: { "content-type": "application/json" }, body: JSON.stringify({ lang, texts: texts.slice(i, i + MT_MAX_TEXTS) }) });
        if (!r.ok) continue;
        const j = (await r.json()) as { translations: Record<string, string> };
        Object.entries(j.translations).forEach(([k, v]) => mtCache.set(`${lang}:${k}`, v));
        mtListeners.forEach((f) => f());
      } catch { /* the screen keeps the original text */ }
    }
  }
}

/* On an English screen only texts that look French are sent, so an English clinic never pays for translations. */
const FRENCH = /[àâçéèêëîïôûùüÿœ]|\b(bonjour|bonsoir|merci|vous|votre|vos|nous|avez|avons|pour|dans|une|des|les|est|je|suis|salut|cordialement|répondez)\b/i;

function mtLookup(lang: Lang, text: string | null | undefined): string {
  if (!text) return text ?? "";
  if (text.length > MT_MAX_CHARS || (lang === "en" && !FRENCH.test(text))) return text;
  const key = `${lang}:${text}`;
  const hit = mtCache.get(key);
  if (hit) return hit;
  if (!mtAsked.has(key)) {
    mtAsked.add(key);
    mtWaiting.add(key);
    mtTimer ??= setTimeout(mtFlush, 40);
  }
  return text;
}
export const locale = () => (current === "fr" ? "fr-FR" : "en-US");

type Vars = Record<string, string | number>;
export function translate(lang: Lang, en: string, vars?: Vars): string {
  let s = lang === "fr" ? fr[en] ?? en : en;
  if (vars) for (const k in vars) s = s.split(`{${k}}`).join(String(vars[k]));
  return s;
}
/** Plural: French treats 0 and 1 as singular, English only 1. */
export const translateN = (lang: Lang, n: number, one: string, many: string, vars?: Vars) =>
  translate(lang, lang === "fr" ? (n < 2 ? one : many) : n === 1 ? one : many, { n, ...vars });
/** Marks a string for translation without translating it yet (data arrays, props). Render it with t(). */
export const T = (en: string) => en;
/** For plain helpers outside React (money, ago). Components use useT(). */
export const tr = (en: string, vars?: Vars) => translate(current, en, vars);

const Ctx = createContext<{ lang: Lang; setLang: (l: Lang) => void }>({ lang: "en", setLang: () => {} });

export function I18nProvider({ initial, children }: { initial: Lang; children: React.ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initial);
  current = lang;  // set during render so children read the right language on the same pass
  useEffect(() => { document.documentElement.lang = lang; }, [lang]);
  const setLang = (l: Lang) => {
    document.cookie = `${LANG_COOKIE}=${l}; path=/; max-age=31536000; samesite=lax`;
    setLangState(l);
  };
  return <Ctx.Provider value={{ lang, setLang }}>{children}</Ctx.Provider>;
}

/** Use in every component that shows text, so it redraws when the language changes. */
export function useT() {
  const { lang } = useContext(Ctx);
  const [, redraw] = useState(0);
  useEffect(() => {
    const f = () => redraw((n) => n + 1);
    mtListeners.add(f);
    return () => { mtListeners.delete(f); };
  }, []);
  return {
    lang,
    t: (en: string, vars?: Vars) => translate(lang, en, vars),
    tn: (n: number, one: string, many: string, vars?: Vars) => translateN(lang, n, one, many, vars),
    /** Text with inline tags, for example a link or bold part written as angle-bracket pairs in the English text. */
    tx: (en: string, tags: Record<string, (inner: string) => ReactNode>, vars?: Vars): ReactNode[] =>
      translate(lang, en, vars).split(/(<(\w+)>.*?<\/\2>)/g).reduce<ReactNode[]>((out, part, i, all) => {
        if (i % 3 === 2) return out;  // the captured tag name
        if (i % 3 === 1) {
          const m = part.match(/^<(\w+)>(.*)<\/\1>$/);
          out.push(<Fragment key={i}>{m && tags[m[1]] ? tags[m[1]](m[2]) : part}</Fragment>);
        } else if (part) out.push(part);
        return out;
      }, []),
    /** Short labels the API writes in English (badges, card context, signals). */
    ts: (text: string | null | undefined) => serverText(lang, text),
    /** A stored message, translated for display. */
    mt: (text: string | null | undefined) => mtLookup(lang, text),
    /** Text from the API that may be a known label (ts) or a free message (mt). */
    show: (text: string | null | undefined) => {
      const known = serverText(lang, text);
      return known !== text ? known : mtLookup(lang, text);
    },
  };
}
export const useLang = () => useContext(Ctx);

export function LangToggle({ className }: { className?: string }) {
  const { lang, setLang } = useContext(Ctx);
  // translate="no": on a French page a browser translates the label "EN" (French for "in") and shows "IN".
  return (
    <div className={`langtoggle notranslate${className ? " " + className : ""}`} translate="no" role="group" aria-label={lang === "fr" ? "Langue" : "Language"}>
      {(["en", "fr"] as const).map((l) => (
        <button key={l} type="button" className={l === lang ? "langtoggle__on" : undefined} aria-pressed={l === lang}
          lang={l} onClick={() => setLang(l)} title={l === "en" ? "English" : "Français"}>{l.toUpperCase()}</button>
      ))}
    </div>
  );
}
