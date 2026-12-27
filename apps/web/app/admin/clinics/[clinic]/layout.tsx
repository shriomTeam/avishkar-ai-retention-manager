import { AdminShell } from "@/components/admin-shell";

export default function ClinicLayout({ children }: { children: React.ReactNode }) {
  return <AdminShell>{children}</AdminShell>;
}
