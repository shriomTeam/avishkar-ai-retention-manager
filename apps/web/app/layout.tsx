import type { Metadata, Viewport } from "next";
import "@tabler/icons-webfont/dist/tabler-icons.min.css";
import "./design.css";
import "./extras.css";
import "./polish.css";
import "./app-polish.css";
import { Inter } from "next/font/google";
import { cookies } from "next/headers";
import { ToastProvider } from "@/components/toast";
import { I18nProvider, type Lang } from "@/lib/i18n";
import { RegionProvider, type Region } from "@/lib/region";

const inter = Inter({ subsets: ["latin"], display: "swap", variable: "--font-inter" });

export const metadata: Metadata = { title: { default: "Avishkar - AI Retention Manager", template: "%s · Avishkar" } };
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const chosen = (await cookies()).get("lang")?.value;  // reading a cookie also keeps REGION read at run time
  const region: Region = process.env.REGION === "eu" ? "eu" : "us";
  const lang: Lang = chosen === "fr" || (!chosen && region === "eu") ? "fr" : "en";
  return (
    <html lang={lang} className={inter.variable}>
      <body style={{ fontFamily: "var(--font-inter), -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif" }}>
        <RegionProvider region={region}><I18nProvider initial={lang}><ToastProvider>{children}</ToastProvider></I18nProvider></RegionProvider>
      </body>
    </html>
  );
}
