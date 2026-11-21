// Links endpoints (spec 8.1). Types mirror backend/app/modules/links/schemas.py exactly.
import { request } from "../../shared/api/client";

export type LinkStatus = "active" | "deleted" | "disabled";

export interface Link {
  id: string;
  code: string;
  short_url: string;
  is_custom_alias: boolean;
  title: string | null;
  destination_url: string;
  destination_version: number;
  status: LinkStatus;
  deleted_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface LinkPage {
  items: Link[];
  next_cursor: string | null;
}

export interface AliasAvailability {
  available: boolean;
  reason: "taken" | "reserved" | "invalid_format" | null;
}

export interface DestinationVersion {
  version: number;
  url: string;
  previous_url: string | null;
  changed_by: string;
  created_at: string;
}

export interface CreateLinkInput {
  destination_url: string;
  alias?: string | null;
  title?: string | null;
}

export interface UpdateLinkInput {
  destination_url?: string;
  title?: string | null;
}

export const PAGE_MAX = 100; // backend limit cap

const enc = encodeURIComponent;

export const linksApi = {
  create: (input: CreateLinkInput) => request<Link>("/api/v1/links", { method: "POST", body: input }),

  list: (
    params: { status?: "active" | "deleted"; q?: string; limit?: number; cursor?: string | null },
    signal?: AbortSignal,
  ) =>
    request<LinkPage>("/api/v1/links", {
      query: { status: params.status, q: params.q?.trim(), limit: params.limit, cursor: params.cursor },
      signal,
    }),

  get: (id: string, signal?: AbortSignal) => request<Link>(`/api/v1/links/${enc(id)}`, { signal }),

  update: (id: string, input: UpdateLinkInput) =>
    request<Link>(`/api/v1/links/${enc(id)}`, { method: "PATCH", body: input }),

  remove: (id: string) => request<void>(`/api/v1/links/${enc(id)}`, { method: "DELETE" }),

  restore: (id: string) => request<Link>(`/api/v1/links/${enc(id)}/restore`, { method: "POST" }),

  history: (id: string, signal?: AbortSignal) =>
    request<{ items: DestinationVersion[] }>(`/api/v1/links/${enc(id)}/history`, { signal }),

  aliasAvailability: (alias: string, signal?: AbortSignal) =>
    request<AliasAvailability>(`/api/v1/aliases/${enc(alias)}/availability`, { signal }),

  /** Every link in a status, following cursors (dashboard counts; there is no count endpoint). */
  async listAll(status: "active" | "deleted", signal?: AbortSignal, cap = 2000): Promise<{ items: Link[]; truncated: boolean }> {
    const items: Link[] = [];
    let cursor: string | null = null;
    do {
      const page: LinkPage = await linksApi.list({ status, limit: PAGE_MAX, cursor }, signal);
      items.push(...page.items);
      cursor = page.next_cursor;
    } while (cursor && items.length < cap);
    return { items, truncated: cursor !== null };
  },
};
