// Central fetch wrapper: JSON in/out, cookie session (credentials: "include"),
// RFC 9457 Problem Details -> typed ApiError. No tokens are ever stored client-side.

export interface FieldError {
  field: string;
  message: string;
}

export interface ProblemBody {
  type?: string;
  title?: string;
  status?: number;
  code?: string;
  detail?: string;
  errors?: FieldError[];
  request_id?: string | null;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly fieldErrors: FieldError[];
  readonly requestId: string | null;
  readonly retryAfterSeconds: number | null;

  constructor(status: number, body: ProblemBody, retryAfter: string | null) {
    super(body.detail || defaultMessage(status));
    this.name = "ApiError";
    this.status = status;
    this.code = body.code || (status === 0 ? "network_error" : `http_${status}`);
    this.fieldErrors = Array.isArray(body.errors) ? body.errors : [];
    this.requestId = body.request_id ?? null;
    const n = retryAfter === null ? NaN : Number.parseInt(retryAfter, 10);
    this.retryAfterSeconds = Number.isFinite(n) && n >= 0 ? n : null;
  }

  /** Field-level messages keyed by the last path segment ("destination_url", "alias", ...). */
  fields(): Record<string, string> {
    const out: Record<string, string> = {};
    for (const e of this.fieldErrors) {
      const key = e.field.split(".").pop() || e.field;
      if (!(key in out)) out[key] = e.message;
    }
    return out;
  }
}

export function defaultMessage(status: number): string {
  if (status === 0) return "Can't reach LinkForge. Check your connection and try again.";
  if (status === 401) return "Your session has ended. Log in again.";
  if (status === 403) return "You don't have access to this.";
  if (status === 404) return "Not found.";
  if (status === 410) return "This is no longer available.";
  if (status === 422) return "Some fields need attention.";
  if (status === 429) return "Too many attempts. Wait a moment and try again.";
  if (status >= 500) return "LinkForge had a problem. Try again in a moment.";
  return "Something went wrong.";
}

export function formatWait(seconds: number): string {
  if (seconds < 60) return `${seconds} second${seconds === 1 ? "" : "s"}`;
  const m = Math.ceil(seconds / 60);
  return `${m} minute${m === 1 ? "" : "s"}`;
}

/** Human message for any thrown value; adds the wait for 429 and the request id for 5xx. */
export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 429 && err.retryAfterSeconds !== null) {
      // Replace a vague server "Try again later." with the precise wait.
      const base = err.message.replace(/\s*Try again later\.?$/i, "");
      return `${base} Try again in ${formatWait(err.retryAfterSeconds)}.`;
    }
    if (err.status >= 500 && err.requestId) return `${err.message} (Reference: ${err.requestId})`;
    return err.message;
  }
  return "Something went wrong.";
}

// Listeners told when any request comes back 401, so the auth layer can drop the user.
type Listener = () => void;
const unauthorizedListeners = new Set<Listener>();
export function onUnauthorized(fn: Listener): () => void {
  unauthorizedListeners.add(fn);
  return () => {
    unauthorizedListeners.delete(fn);
  };
}

// Told when the server says the account is pending deletion (A1 restricted session).
const pendingListeners = new Set<Listener>();
export function onPendingDeletion(fn: Listener): () => void {
  pendingListeners.add(fn);
  return () => {
    pendingListeners.delete(fn);
  };
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
  signal?: AbortSignal;
  /** Don't broadcast 401 (the initial /me probe and login itself). */
  silent401?: boolean;
}

let fetcher: typeof fetch = (...args) => fetch(...args);
/** Test hook. */
export function setFetcher(f: typeof fetch): void {
  fetcher = f;
}

export function buildUrl(path: string, query?: RequestOptions["query"]): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";

  let res: Response;
  try {
    res = await fetcher(buildUrl(path, opts.query), {
      method: opts.method ?? "GET",
      headers,
      body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
      credentials: "include",
      signal: opts.signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(0, {}, null);
  }

  if (res.ok) {
    if (res.status === 204 || res.status === 205) return undefined as T;
    const text = await res.text();
    return (text ? JSON.parse(text) : undefined) as T;
  }

  let body: ProblemBody = {};
  try {
    const text = await res.text();
    body = text ? (JSON.parse(text) as ProblemBody) : {};
  } catch {
    body = {}; // non-JSON error page (e.g. a proxy 502): use the default message
  }
  const err = new ApiError(res.status, body, res.headers.get("Retry-After"));
  if (res.status === 401 && !opts.silent401) unauthorizedListeners.forEach((fn) => fn());
  if (res.status === 403 && err.code === "account_pending_deletion") pendingListeners.forEach((fn) => fn());
  throw err;
}

export function isAbort(e: unknown): boolean {
  return e instanceof DOMException && e.name === "AbortError";
}
