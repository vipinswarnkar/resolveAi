import { DEMO_FRONTEND } from "@/demo/flag";
import type { AuthResponse } from "./types";

const BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "").trim().replace(/\/+$/, ""); // a trailing slash would give //api/v1
const API = `${BASE}/api/v1`;
const ACCESS = "resolveai.access";
const REFRESH = "resolveai.refresh";
const COOKIE_MODE = "resolveai.cookie";

export class ApiError extends Error {
  status: number;
  code: string;
  details?: unknown;
  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
  /** Field-level messages from a 422 validation error, keyed by field name. */
  get fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    if (Array.isArray(this.details)) {
      for (const d of this.details as { field?: string; message?: string }[]) {
        if (d.field && d.message && !out[d.field]) out[d.field] = d.message;
      }
    }
    return out;
  }
}

/* Token storage. localStorage keeps the session across reloads; the trade-off (readable by any script
   running on this origin) is documented in docs/ARCHITECTURE.md. Tokens are never logged. */
export const tokens = {
  get access() { try { return localStorage.getItem(ACCESS); } catch { return null; } },
  get refresh() { try { return localStorage.getItem(REFRESH); } catch { return null; } },
  /** True when the server keeps the refresh token in an HttpOnly cookie (AUTH_REFRESH_COOKIE): JS never sees it. */
  get cookieMode() { try { return localStorage.getItem(COOKIE_MODE) === "1"; } catch { return false; } },
  set(access: string, refresh: string) {
    try {
      localStorage.setItem(ACCESS, access);
      if (refresh) { localStorage.setItem(REFRESH, refresh); localStorage.removeItem(COOKIE_MODE); }
      else { localStorage.removeItem(REFRESH); localStorage.setItem(COOKIE_MODE, "1"); } // empty = the cookie carries it
    } catch { /* storage unavailable */ }
  },
  clear() {
    try { localStorage.removeItem(ACCESS); localStorage.removeItem(REFRESH); localStorage.removeItem(COOKIE_MODE); } catch { /* storage unavailable */ }
  },
};

/**
 * The one place a request leaves the app. With VITE_DEMO_MODE=true (frontend-only portfolio demo) it is answered by the in-browser
 * demo engine and never touches the network; otherwise it is a normal fetch. The engine is loaded lazily and, because the flag is a
 * build-time constant, is not part of a normal build.
 */
async function transport(url: URL | string, init: RequestInit): Promise<Response> {
  if (DEMO_FRONTEND) {
    const { demoFetch } = await import("@/demo/engine");
    return demoFetch(new URL(String(url), window.location.origin), init);
  }
  return fetch(url, init);
}

type Listener = () => void;
let onSessionExpired: Listener = () => {};
export function setSessionExpiredHandler(fn: Listener) { onSessionExpired = fn; }

let refreshing: Promise<boolean> | null = null;
/** Single-flight refresh: concurrent 401s share one request; the slot is freed the moment it settles. */
function refreshTokens(): Promise<boolean> {
  if (refreshing) return refreshing;
  const refresh = tokens.refresh;
  if (!refresh && !tokens.cookieMode) return Promise.resolve(false);
  const attempt = (async () => {
    try {
      // Cookie mode: no body; the browser attaches the HttpOnly cookie and the custom header is the CSRF guard.
      const r = await transport(`${API}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-Requested-With": "resolveai" },
        body: refresh ? JSON.stringify({ refresh_token: refresh }) : undefined,
      });
      if (!r.ok) return false;
      const t = (await r.json()) as { access_token: string; refresh_token: string };
      tokens.set(t.access_token, t.refresh_token);
      return true;
    } catch {
      return false;
    }
  })();
  refreshing = attempt;
  void attempt.finally(() => { if (refreshing === attempt) refreshing = null; });
  return attempt;
}

async function toError(r: Response): Promise<ApiError> {
  let code = "http_error";
  let message = `Request failed (${r.status})`;
  let details: unknown;
  try {
    const body = await r.json();
    if (body?.error) {
      code = body.error.code ?? code;
      message = body.error.message ?? message;
      details = body.error.details;
    }
  } catch { /* non-JSON error body */ }
  return new ApiError(r.status, code, message, details);
}

interface Options {
  method?: string;
  body?: unknown;
  form?: FormData;
  query?: Record<string, string | number | undefined | null>;
  auth?: boolean;
  signal?: AbortSignal;
}

export async function raw(path: string, opts: Options = {}, retried = false): Promise<Response> {
  const url = new URL(`${API}${path}`, window.location.origin);
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, String(v));
  }
  const headers: Record<string, string> = {};
  if (opts.auth !== false && tokens.access) headers.Authorization = `Bearer ${tokens.access}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(opts.body); }

  const r = await transport(url, { method: opts.method ?? "GET", headers, body, signal: opts.signal });
  if (r.status === 401 && opts.auth !== false) {
    // Try one refresh; if that fails, or the retried request is still rejected, the session is over.
    if (!retried && (await refreshTokens())) return raw(path, opts, true);
    tokens.clear();
    onSessionExpired();
  }
  if (!r.ok) throw await toError(r);
  return r;
}

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const r = await raw(path, opts);
  if (r.status === 204) return undefined as T;
  const text = await r.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/** A list endpoint that reports its full size in ``X-Total-Count`` (falls back to the page length if absent). */
export async function apiPaged<T>(path: string, opts: Options = {}): Promise<{ items: T[]; total: number }> {
  const r = await raw(path, opts);
  const text = await r.text();
  const items = (text ? JSON.parse(text) : []) as T[];
  const header = Number(r.headers.get("X-Total-Count"));
  return { items, total: Number.isFinite(header) && r.headers.has("X-Total-Count") ? header : items.length };
}

/** Download a file endpoint with the auth header and hand it to the browser as a save-as. */
export async function download(path: string, filename: string, query?: Options["query"]): Promise<void> {
  const r = await raw(path, { query });
  const blob = await r.blob();
  const href = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = href;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
}

export async function health(): Promise<{ status: string; mock_mode: boolean; environment: string }> {
  if (DEMO_FRONTEND) return { status: "ok", mock_mode: true, environment: "demo" };
  const r = await fetch(`${BASE}/health`);
  if (!r.ok) throw await toError(r);
  return r.json();
}

export type { AuthResponse };
