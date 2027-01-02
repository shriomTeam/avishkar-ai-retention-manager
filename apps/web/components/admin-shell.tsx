"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { SessionGuard } from "@/components/session-guard";
import { post, useApi } from "@/lib/api";

/** The frame of every platform admin page: who is signed in, and nothing shows before that is known. */
export function AdminShell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { data: me, error } = useApi<{ email: string }>("/admin/me");
  if (error) return <div className="login"><div className="login__card"><div className="state state--error">{error}</div></div></div>;
  if (!me) return <div className="login" aria-busy="true"><div className="skeleton" style={{ width: 220, height: 24 }} /></div>;
  const signOut = async () => { await post("/admin/auth/logout"); router.push("/admin/login"); };
  return (
    <>
      <SessionGuard prefix="/admin" />
      <div className="topbar" style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, padding: "12px 16px" }}>
        <Link href="/admin" className="brand" style={{ padding: 0, color: "inherit", textDecoration: "none" }}><div className="brand__mark">∞</div><div className="brand__name">avishkar · platform admin</div></Link>
        <nav style={{ display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap" }}>
          <Link href="/admin">Clinics</Link>
          <Link href="/admin/whatsapp">WhatsApp</Link>
          <Link href="/admin/recovery">Recovery estimate</Link>
          <button className="conn__btn" onClick={signOut}>{me.email} · Sign out</button>
        </nav>
      </div>
      <main className="main">{children}</main>
    </>
  );
}
