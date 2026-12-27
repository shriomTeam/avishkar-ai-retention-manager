"use client";
import { createContext, useContext } from "react";

export type Me = {
  user: { id: string; email: string; name: string; role: string };
  tenant: { id: string; name: string; location: string; timezone: string; currency?: string;
    demo?: { enabled: boolean; phone: string | null; email: string | null }; quiet_hours_off?: boolean };
};
export const MeCtx = createContext<Me | null>(null);
export const useMe = () => useContext(MeCtx);
