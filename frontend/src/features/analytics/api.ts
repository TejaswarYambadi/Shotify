// Analytics endpoints (spec 8.1). Types mirror backend/app/modules/analytics/schemas.py.
import { request } from "../../shared/api/client";

export type Range = "7d" | "30d" | "90d" | "12m";
export const RANGES: { value: Range; label: string }[] = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "90d", label: "90 days" },
  { value: "12m", label: "12 months" },
];

export interface DailyPoint {
  day: string; // UTC date, YYYY-MM-DD
  clicks: number;
}

export interface BreakdownItem {
  value: string | null; // null = unknown country / direct referrer
  clicks: number;
}

export interface Analytics {
  total: number;
  daily: DailyPoint[];
  countries: BreakdownItem[];
  devices: BreakdownItem[];
  browsers: BreakdownItem[];
  os: BreakdownItem[];
  referrers: BreakdownItem[];
  versions: { version: number; clicks: number }[];
}

export interface LinkSummary {
  link_id: string;
  clicks_30d: number;
}

export const SUMMARY_MAX_IDS = 100;

export const analyticsApi = {
  forLink: (id: string, range: Range, includeBots: boolean, signal?: AbortSignal) =>
    request<Analytics>(`/api/v1/links/${encodeURIComponent(id)}/analytics`, {
      query: { range, include_bots: includeBots },
      signal,
    }),

  /** 30-day non-bot clicks, batched in groups of 100 (backend cap). */
  async summaries(ids: string[], signal?: AbortSignal): Promise<Map<string, number>> {
    const out = new Map<string, number>();
    for (let i = 0; i < ids.length; i += SUMMARY_MAX_IDS) {
      const chunk = ids.slice(i, i + SUMMARY_MAX_IDS);
      if (chunk.length === 0) continue;
      const res = await request<{ items: LinkSummary[] }>("/api/v1/analytics/link-summaries", {
        query: { link_ids: chunk.join(",") },
        signal,
      });
      for (const s of res.items) out.set(s.link_id, s.clicks_30d);
    }
    return out;
  },
};
