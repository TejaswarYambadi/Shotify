// Pure display helpers (unit-tested in format.test.ts).

const intFmt = new Intl.NumberFormat("en-US");
export const formatInt = (n: number) => intFmt.format(n);

export function formatCompact(n: number): string {
  if (n < 10_000) return intFmt.format(n);
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 }).format(n);
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** "YYYY-MM-DD" (UTC day) -> "12 Nov" without timezone drift. */
export function formatDay(day: string, withYear = false): string {
  const [y, m, d] = day.split("-").map(Number);
  const date = new Date(Date.UTC(y, m - 1, d));
  return date.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    ...(withYear ? { year: "numeric" } : {}),
    timeZone: "UTC",
  });
}

/** Split a short URL into host part and code for the token display. */
export function splitShortUrl(shortUrl: string, code: string): { prefix: string; code: string } {
  const withoutScheme = shortUrl.replace(/^https?:\/\//, "");
  const prefix = withoutScheme.endsWith(code) ? withoutScheme.slice(0, -code.length) : `${withoutScheme}/`;
  return { prefix, code };
}

/** Remove scheme for compact display of destinations. */
export function displayUrl(url: string): string {
  return url.replace(/^https?:\/\//, "").replace(/\/$/, "");
}

let regionNames: Intl.DisplayNames | null = null;
/** ISO 3166 alpha-2 -> country name; null -> "Unknown". */
export function countryName(code: string | null): string {
  if (!code) return "Unknown";
  try {
    regionNames ??= new Intl.DisplayNames(["en"], { type: "region" });
    return regionNames.of(code.toUpperCase()) ?? code;
  } catch {
    return code;
  }
}

/** Breakdown label for a dimension; the backend uses null for unknown/direct. */
export function breakdownLabel(dimension: string, value: string | null): string {
  if (dimension === "countries") return countryName(value);
  if (value === null || value === "") return dimension === "referrers" ? "Direct / none" : "Unknown";
  if (dimension === "devices" || dimension === "os" || dimension === "browsers") {
    return value.charAt(0).toUpperCase() + value.slice(1);
  }
  return value;
}

/** Sum several zero-filled daily series (same window) into one, keyed by day. */
export function sumDaily(series: { day: string; clicks: number }[][]): { day: string; clicks: number }[] {
  const totals = new Map<string, number>();
  for (const s of series) for (const p of s) totals.set(p.day, (totals.get(p.day) ?? 0) + p.clicks);
  return [...totals.entries()].sort(([a], [b]) => (a < b ? -1 : 1)).map(([day, clicks]) => ({ day, clicks }));
}

/** Days left (rounded up, min 0) until iso + windowDays. */
export function daysLeft(iso: string, windowDays: number, now = Date.now()): number {
  const end = new Date(iso).getTime() + windowDays * 86_400_000;
  return Math.max(0, Math.ceil((end - now) / 86_400_000));
}

// Client-side mirror of backend links/validation.py (ALIAS_RE, RESERVED_ALIASES), used
// only to give instant feedback and skip pointless availability calls. The server
// remains the authority: it re-validates on create.
const ALIAS_RE = /^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$/;
const RESERVED = new Set(["api", "app", "admin", "health", "docs", "static", "assets", "favicon.ico", "robots.txt"]);

export const normalizeAlias = (raw: string) => raw.trim().toLowerCase();

export type AliasCheck = "empty" | "ok" | "invalid_format" | "reserved";
export function checkAliasShape(raw: string): AliasCheck {
  const v = normalizeAlias(raw);
  if (!v) return "empty";
  if (RESERVED.has(v)) return "reserved";
  return ALIAS_RE.test(v) ? "ok" : "invalid_format";
}

export const ALIAS_RULE = "3–50 characters: a–z, 0–9 and hyphens, not starting or ending with a hyphen.";
