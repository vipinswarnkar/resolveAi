/** Automated accessibility checks (axe-core) on the main screens. Catches missing labels, roles, names and landmarks;
 *  colour contrast needs a real browser and is excluded here. This is not a substitute for a manual audit. */
import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { ForgotPasswordPage, LoginPage, RegisterPage } from "@/pages/AuthPages";
import { ComplaintsPage } from "@/pages/Complaints";
import { DashboardPage } from "@/pages/Dashboard";
import { LandingPage } from "@/pages/Landing";
import { NotFoundPage } from "@/pages/NotFound";
import { SettingsPage } from "@/pages/Settings";
import { VaultPage } from "@/pages/Vault";
import { USER, axeViolations, complaint, mockApi, renderApp, signIn } from "@/test/utils";

const HEALTH = { "GET /health": { status: "ok", mock_mode: false, environment: "production" } };
const SUMMARY = {
  total_complaints: 1, active_complaints: 1, awaiting_approval: 0, resolved_complaints: 0, pending_follow_ups: 0, overdue_follow_ups: 0,
  status_distribution: [{ status: "investigating", count: 1 }],
  recent_activity: [{ complaint_id: "c1", complaint_title: "Faulty headphones", event_type: "draft_generated", description: "Draft v1 generated", created_at: "2026-02-01T10:00:00" }],
};

beforeEach(() => localStorage.clear());

async function clean(ui: React.ReactElement, ready: () => Promise<unknown>) {
  const { container } = renderApp(ui);
  await ready();
  expect(await axeViolations(container)).toEqual([]);
}

describe("accessibility (axe)", () => {
  it("landing page", async () => {
    mockApi(HEALTH);
    await clean(<LandingPage />, () => screen.findByRole("heading", { level: 1 }));
  });

  it.each([
    ["login", <LoginPage key="l" />, /sign in/i],
    ["register", <RegisterPage key="r" />, /create/i],
    ["forgot password", <ForgotPasswordPage key="f" />, /reset|forgot/i],
  ])("%s form", async (_n, ui, heading) => {
    mockApi(HEALTH);
    await clean(ui, () => screen.findByRole("heading", { name: heading }));
  });

  it("not found page", async () => {
    mockApi(HEALTH);
    await clean(<NotFoundPage />, () => screen.findByRole("heading"));
  });

  it("dashboard with data", async () => {
    signIn();
    mockApi({ "GET /api/v1/auth/me": USER, "GET /api/v1/dashboard/summary": SUMMARY });
    await clean(<DashboardPage />, () => screen.findByText("Draft v1 generated"));
  });

  it("complaints list", async () => {
    signIn();
    mockApi({ "GET /api/v1/auth/me": USER, "GET /api/v1/complaints": { items: [complaint()], total: 1, page: 1, page_size: 10 } });
    await clean(<ComplaintsPage />, () => screen.findByText("Refund refused for faulty headphones"));
  });

  it("evidence vault", async () => {
    signIn();
    mockApi({ "GET /api/v1/auth/me": USER, "GET /api/v1/evidence": [{
      id: "e1", complaint_id: "c1", complaint_title: "Refund refused", original_filename: "invoice.pdf", mime_type: "application/pdf",
      file_size: 1000, category: "invoice", extraction_status: "completed", extracted_preview: null, extracted_info: null, meta: null, created_at: "2026-01-01T00:00:00Z",
    }] });
    await clean(<VaultPage />, () => screen.findByText("invoice.pdf"));
  });

  it("settings", async () => {
    signIn();
    mockApi({ ...HEALTH, "GET /api/v1/auth/me": USER, "GET /api/v1/auth/mfa": { enabled: false, recovery_codes_left: 0 }, "GET /api/v1/auth/me/activity": [] });
    await clean(<SettingsPage />, () => screen.findByText("Your email address is confirmed."));
  });
});
