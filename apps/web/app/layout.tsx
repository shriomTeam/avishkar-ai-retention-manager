import type { Metadata, Viewport } from "next";
import "@tabler/icons-webfont/dist/tabler-icons.min.css";
import "./design.css";
import "./extras.css";
import "./polish.css";
import "./app-polish.css";
import { Inter } from "next/font/google";
import { ToastProvider } from "@/components/toast";

const inter = Inter({ subsets: ["latin"], display: "swap", variable: "--font-inter" });

export const metadata: Metadata = { title: { default: "Avishkar - AI Retention Manager", template: "%s · Avishkar" } };
export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={inter.variable}>
      <body style={{ fontFamily: "var(--font-inter), -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif" }}>
        <ToastProvider>{children}</ToastProvider>
      </body>
    </html>
  );
}
