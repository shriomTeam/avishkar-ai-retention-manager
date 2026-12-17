/* Every time zone for the Settings picker, as IANA names (America/Phoenix, Europe/Paris, ...).
   The list comes from the browser itself, so it matches the zones the API accepts (Python's zoneinfo).
   A browser too old for Intl.supportedValuesOf falls back to the US zones the clinics started with. */

const FALLBACK = ["America/New_York", "America/Chicago", "America/Denver", "America/Phoenix",
  "America/Los_Angeles", "America/Anchorage", "Pacific/Honolulu"];

let cached: string[] | undefined;

function all(): string[] {
  if (cached) return cached;
  let zones = FALLBACK;
  try {
    const supported = (Intl as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf?.("timeZone");
    if (supported?.length) zones = supported;
  } catch { /* an old browser: the fallback stands */ }
  // Some browsers leave UTC out of the list; the API takes it, so clinics that run on it can pick it.
  const named = zones.includes("UTC") ? zones : ["UTC", ...zones];
  cached = [...named].sort((a, b) => a.localeCompare(b));
  return cached;
}

/** Every zone, with `current` kept in the list even when the browser does not know it. */
export function timeZones(current?: string | null): string[] {
  const base = all();
  return current && !base.includes(current) ? [current, ...base] : base;
}
