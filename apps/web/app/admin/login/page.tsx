"use client";
import { SignIn } from "@/components/signin";

export default function AdminLoginPage() {
  return <SignIn title="Platform admin" sub="For the Avishkar team only" prefix="/admin" redirectTo="/admin" devEmail="admin@radiance.test" />;
}
