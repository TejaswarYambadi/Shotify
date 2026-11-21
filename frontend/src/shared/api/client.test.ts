import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, buildUrl, errorMessage, onUnauthorized, request, setFetcher } from "./client";

function respond(status: number, body?: unknown, headers: Record<string, string> = {}) {
  const init = { status, headers: { "Content-Type": "application/json", ...headers } };
  return new Response(body === undefined ? null : JSON.stringify(body), init);
}

const fake = (fn: () => Promise<Response>) => fn as unknown as typeof fetch;

afterEach(() => setFetcher((...a) => fetch(...a)));

describe("request", () => {
  it("sends JSON with credentials included and parses the response", async () => {
    const spy = vi.fn(async () => respond(200, { ok: 1 }));
    setFetcher(spy as unknown as typeof fetch);
    const out = await request<{ ok: number }>("/api/v1/links", { method: "POST", body: { a: 1 } });
    expect(out).toEqual({ ok: 1 });
    const [, init] = spy.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.credentials).toBe("include");
    expect(init.method).toBe("POST");
    expect(init.body).toBe('{"a":1}');
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
  });

  it("returns undefined for 204", async () => {
    setFetcher(fake(async () => new Response(null, { status: 204 })));
    await expect(request("/api/v1/auth/logout", { method: "POST" })).resolves.toBeUndefined();
  });

  it("maps Problem Details to ApiError with field errors", async () => {
    setFetcher(
      fake(async () =>
        respond(422, {
          code: "validation_failed",
          detail: "One or more fields are invalid.",
          errors: [{ field: "body.destination_url", message: "Only http and https URLs are allowed." }],
          request_id: "r1",
        }),
      ),
    );
    const err = (await request("/x").catch((e) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.code).toBe("validation_failed");
    expect(err.fields()).toEqual({ destination_url: "Only http and https URLs are allowed." });
  });

  it("reads Retry-After on 429 and puts the wait in the message", async () => {
    setFetcher(fake(async () => respond(429, { code: "rate_limited", detail: "Too many attempts." }, { "Retry-After": "90" })));
    const err = (await request("/x").catch((e) => e)) as ApiError;
    expect(err.retryAfterSeconds).toBe(90);
    expect(errorMessage(err)).toBe("Too many attempts. Try again in 2 minutes.");
  });

  it("does not repeat a vague 'Try again later.' next to the exact wait", async () => {
    setFetcher(
      fake(async () =>
        respond(429, { detail: "Too many registration attempts. Try again later." }, { "Retry-After": "3300" }),
      ),
    );
    const err = await request("/x").catch((e) => e);
    expect(errorMessage(err)).toBe("Too many registration attempts. Try again in 55 minutes.");
  });

  it("falls back to a default message for non-JSON errors", async () => {
    setFetcher(fake(async () => new Response("<html>bad gateway</html>", { status: 502 })));
    const err = (await request("/x").catch((e) => e)) as ApiError;
    expect(err.status).toBe(502);
    expect(err.message).toMatch(/had a problem/);
  });

  it("maps network failures to status 0", async () => {
    setFetcher(
      fake(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );
    const err = (await request("/x").catch((e) => e)) as ApiError;
    expect(err.status).toBe(0);
    expect(err.code).toBe("network_error");
  });

  it("broadcasts 401 unless silent", async () => {
    setFetcher(fake(async () => respond(401, { code: "not_authenticated" })));
    const fn = vi.fn();
    const off = onUnauthorized(fn);
    await request("/x").catch(() => undefined);
    await request("/x", { silent401: true }).catch(() => undefined);
    off();
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it("includes the request id for server errors", async () => {
    setFetcher(fake(async () => respond(500, { code: "internal_error", detail: "An unexpected error occurred.", request_id: "abc" })));
    const err = await request("/x").catch((e) => e);
    expect(errorMessage(err)).toBe("An unexpected error occurred. (Reference: abc)");
  });
});

describe("buildUrl", () => {
  it("drops empty values and encodes the rest", () => {
    expect(buildUrl("/l", { q: "a b", cursor: undefined, limit: 20, s: "" })).toBe("/l?q=a+b&limit=20");
    expect(buildUrl("/l")).toBe("/l");
  });
});
