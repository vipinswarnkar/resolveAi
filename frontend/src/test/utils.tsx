import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { vi } from "vitest";
import { AuthProvider } from "@/auth/AuthContext";

type Out = { status?: number; json?: unknown; headers?: Record<string, string> };
type Handler = (req: { url: URL; body: unknown; method: string }) => Out | Promise<Out>;

/** Replace fetch with an in-memory router: keys look like "GET /api/v1/complaints". Records every call. */
export function mockApi(routes: Record<string, Handler | unknown>) {
  const calls: { key: string; body: unknown }[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(typeof input === "string" ? input : input.toString(), "http://localhost");
    const method = (init?.method ?? "GET").toUpperCase();
    const key = `${method} ${url.pathname}`;
    let body: unknown = init?.body;
    if (typeof body === "string") { try { body = JSON.parse(body); } catch { /* keep raw */ } }
    calls.push({ key, body });
    const route = routes[key];
    if (route === undefined) return new Response(JSON.stringify({ error: { code: "not_found", message: `No mock for ${key}` } }), { status: 404 });
    const isResponse = (r: unknown): r is Out =>
      typeof r === "object" && r !== null && !Array.isArray(r) && Object.keys(r).length > 0 && Object.keys(r).every((k) => k === "status" || k === "json" || k === "headers");
    const out = typeof route === "function" ? await (route as Handler)({ url, body, method }) : isResponse(route) ? route : { json: route };
    const status = out.status ?? 200;
    return new Response(status === 204 ? null : JSON.stringify(out.json ?? {}), { status, headers: { "Content-Type": "application/json", ...(out.headers ?? {}) } });
  });
  vi.stubGlobal("fetch", fn);
  return { calls, fn, count: (key: string) => calls.filter((c) => c.key === key).length };
}

export const USER = {
  id: "u1", name: "Asha Rao", email: "asha@example.com", phone: null,
  notification_prefs: { email_updates: true, follow_up_reminders: true }, email_verified: true, is_admin: false, created_at: "2026-01-01T00:00:00",
};

export function signIn() {
  localStorage.setItem("resolveai.access", "access-token");
  localStorage.setItem("resolveai.refresh", "refresh-token");
}

/** Render with router, query client and auth. `path` is the route pattern, `url` the location. */
export function renderApp(ui: ReactElement, { url = "/", path = "*" }: { url?: string; path?: string } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  const utils = render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>
        <AuthProvider>
          <Routes>
            <Route path={path} element={ui} />
            <Route path="*" element={<div data-testid="elsewhere" />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...utils, client };
}

export const complaint = (over: Record<string, unknown> = {}) => ({
  id: "c1", title: "Refund refused for faulty headphones", description: "The headphones stopped working in a week and the company refused a refund.",
  company_name: "Acme Electronics Pvt Ltd", product_or_service: "Headphones", order_reference: "OD123456789", category: "defective_product",
  transaction_amount: "4999.00", transaction_date: "2025-01-15", desired_resolution: "Full refund", prior_contact_date: null,
  prior_contact_summary: null, consumer_phone: null, consumer_address: null, status: "investigating",
  created_at: "2026-02-01T10:00:00", updated_at: "2026-02-01T10:00:00", ...over,
});

export const investigation = (over: Record<string, unknown> = {}) => ({
  id: "i1", complaint_id: "c1", workflow_status: "awaiting_approval", current_agent: null, is_simulated: true,
  intake_result: null, evidence_result: null, policy_result: null, rights_result: null, eligibility_result: null, final_result: null,
  missing_information: null, error_message: null, sources: [], created_at: "2026-02-01T10:00:00", updated_at: "2026-02-01T10:00:00",
  executions: [
    { id: "e1", agent_name: "intake", status: "completed", attempt: 1, input_summary: null, output_summary: "category 'defective_product'", error_message: null, started_at: "2026-02-01T10:00:00", completed_at: "2026-02-01T10:00:01" },
  ],
  ...over,
});

export const eventsPage = (status = "awaiting_approval", events: unknown[] = []) => ({
  investigation_id: "i1", workflow_status: status, current_agent: null, events, last_event_id: events.length,
});

/** Run axe-core on a rendered container. jsdom has no layout, so colour-contrast is excluded (check it in a browser). */
export async function axeViolations(container: Element): Promise<string[]> {
  const axe = (await import("axe-core")).default;
  const res = await axe.run(container, { rules: { "color-contrast": { enabled: false } }, resultTypes: ["violations"] });
  return res.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(" | ")})`);
}
