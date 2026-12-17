import type { Metadata, Viewport } from "next";
import "@tabler/icons-webfont/dist/tabler-icons.min.css";
import "./design.css";
import "./extras.css";
import "./polish.css";
import "./app-polish.css";
import "./clinic.css";
import { Inter } from "next/font/google";
import { cookies } from "next/headers";
import { ToastProvider } from "@/components/toast";
import { I18nProvider, type Lang } from "@/lib/i18n";

const inter = Inter({ subsets: ["latin"], display: "swap", variable: "--font-inter" });

export const metadata: Metadata = { title: { default: "Avishkar - AI Retention Manager", template: "%s · Avishkar" } };
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const lang: Lang = (await cookies()).get("lang")?.value === "fr" ? "fr" : "en";
  return (
    <html lang={lang} className={inter.variable}>
      <body style={{ fontFamily: "var(--font-inter), -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif" }}>
        <I18nProvider initial={lang}><ToastProvider>{children}</ToastProvider></I18nProvider>
      </body>
    </html>
  );
}
