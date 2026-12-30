"use client";
import { createContext, useContext, type ReactNode } from "react";

/* Which region's data this deployment holds. Set by the server (REGION), so screens name the right law and place. */
export type Region = "us" | "eu";

const Ctx = createContext<Region>("us");
export const useRegion = () => useContext(Ctx);
export function RegionProvider({ region, children }: { region: Region; children: ReactNode }) {
  return <Ctx.Provider value={region}>{children}</Ctx.Provider>;
}
