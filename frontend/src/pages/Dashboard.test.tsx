import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { DashboardPage } from "./Dashboard";
import { USER, mockApi, renderApp, signIn } from "@/test/utils";

const summary = (over = {}) => ({
  total_complaints: 3, active_complaints: 2, awaiting_approval: 1, resolved_complaints: 1, pending_follow_ups: 2, overdue_follow_ups: 1,
  status_distribution: [{ status: "investigating", count: 1 }, { status: "awaiting_approval", count: 1 }, { status: "resolved", count: 1 }, { status: "draft", count: 0 }],
  recent_activity: [{ complaint_id: "c1", complaint_title: "Faulty headphones", event_type: "draft_generated", description: "Draft v1 generated", created_at: "2026-02-01T10:00:00" }],
  ...over,
});

beforeEach(() => signIn());

describe("dashboard", () => {
  it("shows an empty state with a clear first step", async () => {
    mockApi({ "GET /api/v1/auth/me": USER, "GET /api/v1/dashboard/summary": summary({ total_complaints: 0, status_distribution: [], recent_activity: [] }), "GET /health": { status: "ok", mock_mode: true, environment: "test" } });
    renderApp(<DashboardPage />);
    expect(await screen.findByText("No complaints yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Start your first complaint/ })).toHaveAttribute("href", "/complaints/new");
  });

  it("shows counts, recent activity and a status chart that has a table alternative", async () => {
    mockApi({ "GET /api/v1/auth/me": USER, "GET /api/v1/dashboard/summary": summary() });
    renderApp(<DashboardPage />);
    expect(await screen.findByText("Welcome, Asha")).toBeInTheDocument();
    const overdue = (await screen.findByText("Overdue follow-ups")).closest("a")!;
    expect(within(overdue).getByText("1")).toBeInTheDocument();
    expect(screen.getByText("Draft v1 generated")).toBeInTheDocument();
    // the chart exposes its data as text, and offers a table view
    expect(screen.getByRole("img", { name: /Complaints by status: .*Investigating 1/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /View as table/ }));
    const table = screen.getByRole("table", { name: "Complaints by status" });
    expect(within(table).getByText("Awaiting approval")).toBeInTheDocument();
    expect(within(table).queryByText("Draft")).not.toBeInTheDocument(); // zero-count statuses are omitted
  });

  it("reports an API failure instead of showing zeros", async () => {
    mockApi({ "GET /api/v1/auth/me": USER, "GET /api/v1/dashboard/summary": { status: 500, json: { error: { code: "server_error", message: "Database unavailable" } } } });
    renderApp(<DashboardPage />);
    expect(await screen.findByText("Could not load your dashboard")).toBeInTheDocument();
    expect(screen.getByText("Database unavailable")).toBeInTheDocument();
  });
});
