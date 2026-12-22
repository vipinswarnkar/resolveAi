import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AdminPage } from "./AdminPage";
import { AdminRoute, ProtectedRoute } from "@/auth/ProtectedRoute";
import { USER, mockApi, renderApp, signIn } from "@/test/utils";

const ADMIN_USER = { ...USER, is_admin: true };

const OVERVIEW = {
  runtime: {
    environment: "production", mock_mode: false, task_runner: "celery", log_format: "json",
    providers: { llm: "claude", search: "tavily", notifier: "smtp" },
    tracing: { enabled: true, content_hidden: true, reason: null },
    malware_scan: "off", refresh_cookie: false, started_at: "2026-12-22T08:00:00Z",
  },
  users_total: 12, users_verified: 9,
  complaints_by_status: [{ label: "draft", count: 3 }], investigations_by_status: [{ label: "completed", count: 5 }],
  evidence_by_status: [], emails_7d: [{ label: "sent", count: 4 }], audit_24h: [{ label: "login:denied", count: 2 }],
};
const EXEC = [{
  id: "e1", investigation_id: "11111111-2222-3333-4444-555555555555", agent_name: "intake", status: "completed", attempt: 1,
  started_at: "2026-12-22T09:00:00Z", duration_ms: 2500, llm_provider: "claude", llm_model: "m-1", llm_calls: 2, llm_failed_calls: 1,
  input_tokens: 300, output_tokens: 120, cost_usd: 0.0123, llm_latency_ms: 2000, has_error: false,
}, {
  id: "e2", investigation_id: "11111111-2222-3333-4444-555555555555", agent_name: "policy", status: "failed", attempt: 2,
  started_at: "2026-12-22T09:01:00Z", duration_ms: null, llm_provider: null, llm_model: null, llm_calls: 0, llm_failed_calls: 0,
  input_tokens: 0, output_tokens: 0, cost_usd: null, llm_latency_ms: 0, has_error: true,
}];
const ROUTES = {
  "GET /api/v1/auth/me": ADMIN_USER,
  "GET /api/v1/admin/overview": OVERVIEW,
  "GET /api/v1/admin/executions": EXEC,
  "GET /api/v1/admin/usage": { window_hours: 24, rows: [{ provider: "claude", model: "m-1", calls: 3, failed_calls: 0, input_tokens: 300, output_tokens: 150, cost_usd: 0.03, cost_complete: false }] },
  "GET /api/v1/admin/metrics": {
    since: "2026-12-22T08:00:00Z", scope: "This API process only. Counters reset on restart.",
    provider_calls: [{ kind: "search", provider: "tavily", task: "policy", outcome: "ok", count: 4, retries: 1, avg_ms: 400, p50_ms: 500, p95_ms: 1000, max_ms: 900, input_tokens: 0, output_tokens: 0 }],
    http: [{ method: "GET", route: "/complaints/{complaint_id}", status_class: "2xx", count: 9, avg_ms: 30, p95_ms: 50 }],
    agents: [{ agent: "intake", status: "completed", count: 5, avg_ms: 120, p95_ms: 250 }],
  },
  "GET /api/v1/admin/audit": [{ created_at: "2026-12-22T09:00:00Z", event: "login", outcome: "denied", user: "abcd1234", ip: "203.0.113.0", request_id: "0123456789abcdef" }],
};

describe("admin monitoring page", () => {
  it("shows runtime, providers and counts, and warns about content-free metadata", async () => {
    signIn();
    mockApi(ROUTES);
    renderApp(<AdminPage />);
    const runtime = await screen.findByTestId("runtime");
    expect(runtime).toHaveTextContent("production");
    expect(runtime).toHaveTextContent("on, content hidden");
    expect(within(screen.getByTestId("providers")).getByText("claude")).toBeInTheDocument();
    expect(screen.getByText("login:denied")).toBeInTheDocument();
    expect(screen.queryByText(/mock mode is on/i)).not.toBeInTheDocument();
  });

  it("says plainly that mock mode is on", async () => {
    signIn();
    mockApi({ ...ROUTES, "GET /api/v1/admin/overview": { ...OVERVIEW, runtime: { ...OVERVIEW.runtime, mock_mode: true } } });
    renderApp(<AdminPage />);
    expect(await screen.findByText(/every provider is simulated/i)).toBeInTheDocument();
  });

  it("lists executions with duration, tokens and unknown cost as n/a", async () => {
    signIn();
    mockApi(ROUTES);
    renderApp(<AdminPage />);
    await userEvent.click(await screen.findByRole("tab", { name: "Executions" }));
    const rows = await screen.findAllByTestId("execution-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("2.5 s");
    expect(rows[0]).toHaveTextContent("300 / 120");
    expect(rows[0]).toHaveTextContent("$0.0123");
    expect(rows[0]).toHaveTextContent("1 failed");
    expect(rows[1]).toHaveTextContent("failed (error)");
    expect(rows[1]).toHaveTextContent("-");
  });

  it("marks a partial cost and refetches when the window changes", async () => {
    signIn();
    const api = mockApi(ROUTES);
    renderApp(<AdminPage />);
    await userEvent.click(await screen.findByRole("tab", { name: "Usage and cost" }));
    expect(await screen.findByTestId("usage-row")).toHaveTextContent("(partial)");
    await userEvent.selectOptions(screen.getByLabelText("Window"), "168");
    await screen.findByTestId("usage-row");
    expect(api.count("GET /api/v1/admin/usage")).toBeGreaterThanOrEqual(2);
  });

  it("states the scope of the in-memory metrics", async () => {
    signIn();
    mockApi(ROUTES);
    renderApp(<AdminPage />);
    await userEvent.click(await screen.findByRole("tab", { name: "Live metrics" }));
    expect(await screen.findByText(/This API process only/)).toBeInTheDocument();
    expect(screen.getByText("/complaints/{complaint_id}")).toBeInTheDocument();
  });

  it("shows audit rows with masked identifiers only", async () => {
    signIn();
    mockApi(ROUTES);
    renderApp(<AdminPage />);
    await userEvent.click(await screen.findByRole("tab", { name: "Audit" }));
    const row = await screen.findByTestId("audit-row");
    expect(row).toHaveTextContent("abcd1234");
    expect(row).toHaveTextContent("203.0.113.0");
    expect(row.textContent).not.toMatch(/@/);
  });

  it("tells the user when monitoring data cannot be loaded", async () => {
    signIn();
    mockApi({ ...ROUTES, "GET /api/v1/admin/overview": { status: 403, json: { error: { code: "forbidden", message: "Administrator access required" } } } });
    renderApp(<AdminPage />);
    expect(await screen.findByText(/Could not load monitoring data/)).toBeInTheDocument();
  });
});

describe("admin route guard", () => {
  const tree = (
    <Routes>
      <Route element={<ProtectedRoute />}>
        <Route element={<AdminRoute />}><Route path="/admin" element={<p>operations page</p>} /></Route>
        <Route path="/dashboard" element={<p>user dashboard</p>} />
      </Route>
    </Routes>
  );

  it("sends a normal user back to their dashboard", async () => {
    signIn();
    mockApi({ "GET /api/v1/auth/me": USER });
    renderApp(tree, { url: "/admin" });
    expect(await screen.findByText("user dashboard")).toBeInTheDocument();
    expect(screen.queryByText("operations page")).not.toBeInTheDocument();
  });

  it("lets an administrator in", async () => {
    signIn();
    mockApi({ "GET /api/v1/auth/me": ADMIN_USER });
    renderApp(tree, { url: "/admin" });
    expect(await screen.findByText("operations page")).toBeInTheDocument();
  });
});
