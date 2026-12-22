import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, setSessionExpiredHandler, tokens } from "./client";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("api client", () => {
  beforeEach(() => { tokens.set("old-access", "old-refresh"); });

  it("sends the bearer token and parses the response", async () => {
    const f = vi.fn(async () => json(200, { ok: true }));
    vi.stubGlobal("fetch", f);
    expect(await api<{ ok: boolean }>("/dashboard/summary")).toEqual({ ok: true });
    const init = (f.mock.calls[0] as unknown as [unknown, RequestInit])[1];
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer old-access");
  });

  it("turns the error envelope into an ApiError with field errors", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(422, { error: { code: "validation_error", message: "Request validation failed", details: [{ field: "email", message: "bad email" }] } })));
    const e = (await api("/x", { method: "POST", body: {} }).catch((x) => x)) as ApiError;
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(422);
    expect(e.code).toBe("validation_error");
    expect(e.fieldErrors).toEqual({ email: "bad email" });
  });

  it("refreshes once on 401 and retries with the new token", async () => {
    const f = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
      const u = String(url);
      if (u.includes("/auth/refresh")) return json(200, { access_token: "new-access", refresh_token: "new-refresh" });
      const auth = (init?.headers as Record<string, string>).Authorization;
      return auth === "Bearer new-access" ? json(200, { id: 1 }) : json(401, { error: { code: "unauthorized", message: "expired" } });
    });
    vi.stubGlobal("fetch", f);
    expect(await api("/auth/me")).toEqual({ id: 1 });
    expect(tokens.access).toBe("new-access");
    expect(f).toHaveBeenCalledTimes(3);
  });

  it("signs the user out when the refresh fails", async () => {
    const expired = vi.fn();
    setSessionExpiredHandler(expired);
    vi.stubGlobal("fetch", vi.fn(async () => json(401, { error: { code: "unauthorized", message: "expired" } })));
    await expect(api("/auth/me")).rejects.toBeInstanceOf(ApiError);
    expect(expired).toHaveBeenCalled();
    expect(tokens.access).toBeNull();
  });

  it("does not attach credentials to unauthenticated calls", async () => {
    const f = vi.fn(async () => json(200, {}));
    vi.stubGlobal("fetch", f);
    await api("/auth/login", { method: "POST", body: {}, auth: false });
    const init = (f.mock.calls[0] as unknown as [unknown, RequestInit])[1];
    expect((init.headers as Record<string, string>).Authorization).toBeUndefined();
  });
});

afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

describe("session tokens", () => {
  it("stores both tokens in the default mode", () => {
    tokens.set("a", "r");
    expect(tokens.access).toBe("a");
    expect(tokens.refresh).toBe("r");
    expect(tokens.cookieMode).toBe(false);
  });

  it("an empty refresh token means the server keeps it in an HttpOnly cookie", () => {
    tokens.set("a", "r");
    tokens.set("a2", "");
    expect(tokens.refresh).toBeNull();
    expect(tokens.cookieMode).toBe(true);
    tokens.clear();
    expect(tokens.cookieMode).toBe(false);
    expect(tokens.access).toBeNull();
  });
});

describe("refresh on 401", () => {
  it("cookie mode: refreshes with the CSRF header, credentials and no body, then retries", async () => {
    tokens.set("old", "");
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, init });
      if (url.endsWith("/auth/refresh")) return json(200, { access_token: "new", refresh_token: "", token_type: "bearer" });
      const auth = (init?.headers as Record<string, string>)?.Authorization;
      return auth === "Bearer new" ? json(200, { ok: true }) : json(401, { error: { code: "unauthorized", message: "expired" } });
    }));
    await expect(api("/complaints")).resolves.toEqual({ ok: true });
    const refresh = calls.find((c) => c.url.endsWith("/auth/refresh"))!;
    expect(refresh.init?.credentials).toBe("include");
    expect((refresh.init?.headers as Record<string, string>)["X-Requested-With"]).toBe("resolveai");
    expect(refresh.init?.body).toBeUndefined();
    expect(tokens.access).toBe("new");
    expect(tokens.cookieMode).toBe(true);
  });

  it("does not try to refresh when there is no refresh token and no cookie mode", async () => {
    tokens.set("old", "r");
    localStorage.removeItem("resolveai.refresh");
    const fn = vi.fn(async () => json(401, { error: { code: "unauthorized", message: "expired" } }));
    vi.stubGlobal("fetch", fn);
    await expect(api("/complaints")).rejects.toMatchObject({ status: 401 });
    expect(fn).toHaveBeenCalledTimes(1);
  });
});
