"use client";
import Link from "next/link";
import { LangToggle, useT } from "@/lib/i18n";

export default function NotFound() {
  const { t } = useT();
  return (
    <main className="lost">
      <LangToggle className="langtoggle--corner" />
      <div className="lost__code">{t("Error 404")}</div>
      <h1>{t("We could not find that page")}</h1>
      <p>{t("The link may be old, or the page may have moved. Your patients and messages are safe.")}</p>
      <Link href="/" className="cta-btn" style={{ textDecoration: "none" }}>{t("Go to Today")}</Link>
    </main>
  );
}
