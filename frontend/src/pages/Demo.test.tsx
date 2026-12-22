import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DemoPage } from "./Demo";
import { LandingPage } from "./Landing";
import { AgentPipeline, agentStates } from "@/components/domain/AgentPipeline";
import { DemoBanner, timeLeft } from "@/components/layout/DemoBanner";
import { USER, investigation, mockApi, renderApp, signIn } from "@/test/utils";
import { render } from "@testing-library/react";

const SCENARIOS = [
  { key: "defective_refund_rejected", title: "Refund rejected for headphones", company_name: "Acme Electronics Pvt Ltd", category: "defective_product", summary: "Left earcup died after five days.", evidence_files: ["invoice.txt", "support_reply.txt"] },
  { key: "delayed_delivery", title: "Washing machine not delivered", company_name: "HomeMart Retail", category: "delayed_delivery", summary: "Three weeks late.", evidence_files: ["order_confirmation.txt"] },
];
const INFO_ON = { enabled: true, session_ttl_hours: 6, max_complaints: 6, max_evidence_per_complaint: 5, max_upload_kb: 1024, scenarios: SCENARIOS, default_scenario: "defective_refund_rejected" };
const GUEST = { ...USER, name: "Demo visitor", email: "guest-ab12@guest.example.com", is_demo: true, demo_expires_at: new Date(Date.now() + 5 * 3600_000).toISOString() };
const LIST = { items: [{ id: "c1", title: "Refund rejected", status: "draft", company_name: "Acme", category: "defective_product", updated_at: "2026-01-01T00:00:00Z", created_at: "2026-01-01T00:00:00Z" }], total: 1, page: 1, page_size: 20 };
const NOT_FOUND = { status: 404, json: { error: { code: "not_found", message: "none" } } };

beforeEach(() => localStorage.clear());

describe("landing page", () => {
  it("shows 'Explore Live Demo' only when the server says it is the demo", async () => {
    mockApi({ "GET /api/v1/demo/info": INFO_ON });
    renderApp(<LandingPage />, { url: "/" });
    expect((await screen.findAllByRole("link", { name: /Explore Live Demo/ })).length).toBeGreaterThan(0);
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("keeps the normal sign-in and register links when it is not the demo", async () => {
    mockApi({ "GET /api/v1/demo/info": { enabled: false } });
    renderApp(<LandingPage />, { url: "/" });
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Explore Live Demo/ })).not.toBeInTheDocument();
  });
});

describe("demo page, visitor without a session", () => {
  it("starts a guest session for the chosen sample and stores the token", async () => {
    const api = mockApi({
      "GET /health": { status: "ok", mock_mode: true },
      "GET /api/v1/demo/info": INFO_ON,
      "POST /api/v1/demo/session": { status: 201, json: { user: GUEST, tokens: { access_token: "guest-access", refresh_token: "guest-refresh", token_type: "bearer" }, complaint_id: "c1" } },
      "GET /api/v1/auth/me": GUEST,
    });
    renderApp(<DemoPage />, { url: "/demo", path: "/demo" });
    const buttons = await screen.findAllByRole("button", { name: /Start with this complaint/ });
    expect(buttons).toHaveLength(2);
    await userEvent.click(buttons[1]);
    await waitFor(() => expect(api.count("POST /api/v1/demo/session")).toBe(1));
    expect(api.calls.find((c) => c.key === "POST /api/v1/demo/session")!.body).toEqual({ scenario: "delayed_delivery" });
    await waitFor(() => expect(localStorage.getItem("resolveai.access")).toBe("guest-access"));
  });

  it("shows the server's message when the demo is at capacity", async () => {
    mockApi({
      "GET /health": { status: "ok", mock_mode: true }, "GET /api/v1/demo/info": INFO_ON,
      "POST /api/v1/demo/session": { status: 503, json: { error: { code: "demo_at_capacity", message: "The demo is busy right now. Please try again in a few minutes." } } },
    });
    renderApp(<DemoPage />, { url: "/demo", path: "/demo" });
    await userEvent.click((await screen.findAllByRole("button", { name: /Start with this complaint/ }))[0]);
    expect(await screen.findByText(/demo is busy right now/i)).toBeInTheDocument();
    expect(localStorage.getItem("resolveai.access")).toBeNull();
  });

  it("explains itself when the deployment is not the demo", async () => {
    mockApi({ "GET /health": { status: "ok", mock_mode: false }, "GET /api/v1/demo/info": { enabled: false } });
    renderApp(<DemoPage />, { url: "/demo", path: "/demo" });
    expect(await screen.findByText(/This is not the public demo/)).toBeInTheDocument();
  });

  it("says what is real and what is simulated", async () => {
    mockApi({ "GET /health": { status: "ok", mock_mode: true }, "GET /api/v1/demo/info": INFO_ON });
    renderApp(<DemoPage />, { url: "/demo", path: "/demo" });
    expect(await screen.findByText("Running for real")).toBeInTheDocument();
    expect(screen.getByText(/Government portals: nothing is ever filed/)).toBeInTheDocument();
  });
});

describe("guided tour is driven by server state", () => {
  function tour(inv: unknown, draft: unknown = NOT_FOUND) {
    signIn();
    return mockApi({
      "GET /health": { status: "ok", mock_mode: true }, "GET /api/v1/auth/me": GUEST, "GET /api/v1/complaints": LIST,
      "GET /api/v1/complaints/c1/investigation": inv, "GET /api/v1/complaints/c1/draft": draft,
    });
  }
  const doneCount = () => screen.queryAllByLabelText("Done").length;

  it("starts with nothing done before the investigation has run", async () => {
    tour(NOT_FOUND);
    renderApp(<DemoPage />, { url: "/demo", path: "/demo" });
    expect(await screen.findByText(/Run the eight-agent investigation/)).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /Start the investigation/ })).toHaveAttribute("href", "/complaints/c1/investigation");
    expect(doneCount()).toBe(0);
  });

  it("ticks steps only from the real workflow status", async () => {
    tour(investigation({ workflow_status: "awaiting_approval" }), { id: "d1" });
    renderApp(<DemoPage />, { url: "/demo", path: "/demo" });
    await screen.findByText(/Edit and approve the draft/);
    await waitFor(() => expect(doneCount()).toBe(3));   // read complaint, investigated, findings; not approved yet
    expect(screen.getByRole("link", { name: /Open the draft/ })).toHaveAttribute("href", "/complaints/c1/builder");
  });

  it("shows every step done only once the workflow has completed after approval", async () => {
    tour(investigation({ workflow_status: "completed" }), { id: "d1" });
    renderApp(<DemoPage />, { url: "/demo", path: "/demo" });
    await waitFor(() => expect(doneCount()).toBe(5));
    expect(screen.getByText(/You have been through the whole flow/)).toBeInTheDocument();
  });

  it("shows a running investigation as in progress", async () => {
    tour(investigation({ workflow_status: "running" }));
    renderApp(<DemoPage />, { url: "/demo", path: "/demo" });
    expect(await screen.findByRole("link", { name: /Watch it run/ })).toBeInTheDocument();
    expect(screen.getByLabelText("In progress")).toBeInTheDocument();
  });
});

describe("demo banner", () => {
  it("is absent for real users", async () => {
    signIn();
    mockApi({ "GET /api/v1/auth/me": USER });
    renderApp(<DemoBanner />, { url: "/dashboard" });
    await waitFor(() => expect(screen.queryByText(/Live demo \(guest\)/)).not.toBeInTheDocument());
  });

  it("states the data is deleted and resets only after confirmation", async () => {
    signIn();
    const api = mockApi({ "GET /api/v1/auth/me": GUEST, "POST /api/v1/demo/reset": { complaint_id: "c9" } });
    renderApp(<DemoBanner />, { url: "/dashboard" });
    expect(await screen.findByText(/Your data is deleted in 4 h/)).toBeInTheDocument();
    const confirm = vi.spyOn(window, "confirm");
    confirm.mockReturnValueOnce(false);
    await userEvent.click(screen.getByRole("button", { name: /Reset demo data/ }));
    expect(api.count("POST /api/v1/demo/reset")).toBe(0);
    confirm.mockReturnValueOnce(true);
    await userEvent.click(screen.getByRole("button", { name: /Reset demo data/ }));
    await waitFor(() => expect(api.count("POST /api/v1/demo/reset")).toBe(1));
    confirm.mockRestore();
  });

  it("formats the time left", () => {
    const now = Date.parse("2026-01-01T00:00:00Z");
    expect(timeLeft("2026-01-01T05:12:00Z", now)).toBe("5 h 12 min");
    expect(timeLeft("2026-01-01T00:42:00Z", now)).toBe("42 min");
    expect(timeLeft("2025-12-31T23:00:00Z", now)).toBe("less than a minute");
    expect(timeLeft(null, now)).toBeNull();
  });
});

describe("agent pipeline", () => {
  const exec = (name: string, status: string, start: string, end: string | null) => ({
    id: name, agent_name: name, status, attempt: 1, input_summary: null, output_summary: `${name} done`, error_message: null, started_at: start, completed_at: end,
  });

  it("shows how long each finished agent took", () => {
    const states = agentStates([exec("intake", "completed", "2026-01-01T10:00:00Z", "2026-01-01T10:00:01.250Z"), exec("policy", "completed", "2026-01-01T10:00:00Z", "2026-01-01T10:00:00.340Z")] as never, [], "running", null);
    render(<AgentPipeline states={states} />);
    expect(screen.getByText(/Done · 1\.3 s/)).toBeInTheDocument();
    expect(screen.getByText(/Done · 340 ms/)).toBeInTheDocument();
  });

  it("marks agents that never ran in an ended workflow as skipped, but not while waiting for approval", () => {
    const ran = [exec("intake", "completed", "2026-01-01T10:00:00Z", "2026-01-01T10:00:01Z")] as never;
    expect(agentStates(ran, [], "cancelled", null).filing.state).toBe("skipped");
    expect(agentStates(ran, [], "awaiting_approval", null).filing.state).toBe("pending");
    expect(agentStates(ran, [], "failed", null).intake.state).toBe("completed");
  });
});
