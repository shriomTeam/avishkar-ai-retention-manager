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
  };
}
export const useLang = () => useContext(Ctx);

export function LangToggle({ className }: { className?: string }) {
  const { lang, setLang } = useContext(Ctx);
  return (
    <div className={`langtoggle${className ? " " + className : ""}`} role="group" aria-label={lang === "fr" ? "Langue" : "Language"}>
      {(["en", "fr"] as const).map((l) => (
        <button key={l} type="button" className={l === lang ? "langtoggle__on" : undefined} aria-pressed={l === lang}
          lang={l} onClick={() => setLang(l)} title={l === "en" ? "English" : "Français"}>{l.toUpperCase()}</button>
      ))}
    </div>
  );
}
