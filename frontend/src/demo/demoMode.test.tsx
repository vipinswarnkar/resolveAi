import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LandingPage } from "@/pages/Landing";
import { NewComplaintPage } from "@/pages/NewComplaint";
import { DemoPage } from "@/pages/Demo";
import { renderApp } from "@/test/utils";
import { _forget } from "./store";
import { clearDemoData, demoFetch } from "./engine";
import { health, tokens } from "@/api/client";

// The flag is a build-time constant; here it is switched on so the real engine answers the app's own API calls.
vi.mock("./flag", () => ({ DEMO_FRONTEND: true }));

let fetchSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  localStorage.clear(); tokens.clear(); _forget(); clearDemoData();
  fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(() => { throw new Error("the frontend-only demo must not use the network"); });
});

// Let the engine's simulated latency (60 ms) settle so a request from one test cannot write into the next test's state.
afterEach(async () => { await new Promise((r) => setTimeout(r, 150)); });

describe("frontend-only demo mode (no backend)", () => {
  it("never touches the network: health and the demo info come from the engine", async () => {
    expect(await health()).toMatchObject({ status: "ok", mock_mode: true });
    renderApp(<LandingPage />, { url: "/" });
    expect((await screen.findAllByRole("link", { name: "Start Interactive Demo" })).length).toBeGreaterThan(0);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("landing shows the demo-mode indicator, both CTAs, the stack and the demo-vs-full explanation", async () => {
    renderApp(<LandingPage />, { url: "/" });
    expect(await screen.findByText("DEMO MODE")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Explore Sample Investigation" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Technology" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /This public demo and the full application/ })).toBeInTheDocument();
    expect(screen.getByText(/LangGraph does not run in the browser/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("'Explore Sample Investigation' starts a guest session with a finished run and opens it", async () => {
    renderApp(<LandingPage />, { url: "/", path: "/" });
    await userEvent.click(await screen.findByRole("button", { name: "Explore Sample Investigation" }));
    await waitFor(() => expect(screen.getByTestId("elsewhere")).toBeInTheDocument());   // navigated away from the landing page
    const stored = JSON.parse(localStorage.getItem("resolveai.demo.v1") ?? "{}");
    expect(stored.complaints).toHaveLength(1);
    // a run that started long enough ago to be complete
    expect(Date.now() - stored.complaints[0].run.startedAt).toBeGreaterThan(10_600);
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("the scenario picker offers all five scenarios without a server-wake or expiry message", async () => {
    renderApp(<DemoPage />, { url: "/demo", path: "/demo" });
    expect(await screen.findAllByRole("button", { name: /Start with this complaint/ })).toHaveLength(5);
    expect(screen.queryByText(/free server/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/deleted after/i)).not.toBeInTheDocument();
    expect(screen.getByText("What this demo is, and is not")).toBeInTheDocument();
  });

  it("the wizard fills from a sample scenario and attaches the matching sample evidence", async () => {
    // a guest session, as "Start Interactive Demo" creates it
    await demoFetch(new URL("http://demo.test/api/v1/demo/session"), { method: "POST", body: "{}" });
    localStorage.setItem("resolveai.access", "demo-access");
    const w = renderApp(<NewComplaintPage />, { url: "/complaints/new", path: "/complaints/new" });
    const picker = await w.findByLabelText("Fill from a sample scenario");
    await waitFor(() => expect(within(picker).getAllByRole("option").length).toBeGreaterThan(1));
    await userEvent.selectOptions(picker, "refund_not_received");
    await waitFor(() => expect((w.container.querySelector("#company_name") as HTMLInputElement).value).toMatch(/QuickBazaar/));
    expect((w.container.querySelector("#category") as HTMLSelectElement).value).toBe("refund_denied");
    for (let i = 0; i < 4; i++) await userEvent.click(w.getByRole("button", { name: "Continue" }));
    expect(w.getByText("Simulated evidence processing")).toBeInTheDocument();
    await userEvent.click(w.getByRole("button", { name: "Use sample evidence" }));
    expect(await w.findByText("bank_statement.txt")).toBeInTheDocument();
    expect(w.getByText("order_invoice.txt")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });
});
