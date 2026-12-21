import { beforeEach, describe, expect, it, vi } from "vitest";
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
