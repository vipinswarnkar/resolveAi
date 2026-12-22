import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { InvestigationPage } from "./Investigation";
import { USER, complaint, eventsPage, investigation, mockApi, renderApp, signIn } from "@/test/utils";

const common = (inv: unknown, status = "awaiting_approval", events: unknown[] = []) => ({
  "GET /api/v1/auth/me": USER,
  "GET /api/v1/complaints/c1": complaint(),
  "GET /api/v1/complaints/c1/investigation": inv,
  "GET /api/v1/complaints/c1/investigation/events": eventsPage(status, events),
});
const open = () => renderApp(<InvestigationPage />, { url: "/complaints/c1/investigation", path: "/complaints/:id/investigation" });

beforeEach(() => signIn());

describe("investigation workspace", () => {
  it("offers to start when nothing has run", async () => {
    const api = mockApi({ ...common({ status: 404, json: { error: { code: "not_found", message: "none" } } }), "POST /api/v1/complaints/c1/investigate": investigation({ workflow_status: "awaiting_approval" }) });
    open();
    await userEvent.click(await screen.findByRole("button", { name: /Start investigation/ }));
    expect(api.count("POST /api/v1/complaints/c1/investigate")).toBe(1);
  });

  it("shows real agent state from the server, and labels simulated runs", async () => {
    mockApi(common(investigation(), "awaiting_approval", [
      { id: 1, event_type: "agent_completed", agent_name: "intake", message: "Intake Agent finished", payload: null, created_at: "2026-02-01T10:00:01" },
    ]));
    open();
    const list = await screen.findByRole("list", { name: "Agent progress" });
    expect(list).toHaveTextContent("Intake");
    expect(list).toHaveTextContent("category 'defective_product'");
    expect(screen.getAllByText("Simulated").length).toBeGreaterThan(0);
    expect(await screen.findByText("Intake Agent finished")).toBeInTheDocument();
  });

  it("links to the draft review at the approval checkpoint, without approving anything", async () => {
    const api = mockApi(common(investigation({ workflow_status: "awaiting_approval" })));
    open();
    expect(await screen.findByText("Your draft is ready for review")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Review the draft/ })).toHaveAttribute("href", "/complaints/c1/builder");
    expect(api.calls.some((c) => c.key.includes("approve"))).toBe(false);
  });

  it("pauses for missing information and sends the answers to resume", async () => {
    const api = mockApi({
      ...common(investigation({ workflow_status: "needs_info", missing_information: [{ field: "desired_resolution", question: "What outcome do you want?", severity: "blocking" }] }), "needs_info"),
      "POST /api/v1/complaints/c1/investigation/answers": investigation({ workflow_status: "awaiting_approval" }),
    });
    open();
    expect(await screen.findByText("The agents need a little more from you")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Submit and resume" }));
    expect(await screen.findByText("This answer is required to continue")).toBeInTheDocument();
    expect(api.count("POST /api/v1/complaints/c1/investigation/answers")).toBe(0);
    await userEvent.type(screen.getByLabelText(/What outcome do you want/), "Full refund");
    await userEvent.click(screen.getByRole("button", { name: "Submit and resume" }));
    await screen.findByRole("list", { name: "Agent progress" });
    const call = api.calls.find((c) => c.key === "POST /api/v1/complaints/c1/investigation/answers");
    expect(call?.body).toEqual({ answers: { desired_resolution: "Full refund" } });
  });

  it("reports a failed run and allows a retry", async () => {
    mockApi(common(investigation({ workflow_status: "failed", error_message: "Policy search failed after 3 attempts", executions: [{ id: "e2", agent_name: "policy", status: "failed", attempt: 3, input_summary: null, output_summary: null, error_message: "timeout", started_at: "2026-02-01T10:00:00", completed_at: null }] }), "failed"));
    open();
    expect(await screen.findByText("The investigation could not finish")).toBeInTheDocument();
    expect(screen.getByText("Policy search failed after 3 attempts")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Resume from where it stopped/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Start over/ })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Agent progress" })).toHaveTextContent("attempt 3");
  });

  it("resumes a failed run from its checkpoint instead of starting a new one", async () => {
    const api = mockApi({
      ...common(investigation({ workflow_status: "failed", error_message: "boom", resume_count: 1 }), "failed"),
      "POST /api/v1/complaints/c1/investigation/resume": investigation({ workflow_status: "running" }),
    });
    open();
    await userEvent.click(await screen.findByRole("button", { name: /Resume from where it stopped/ }));
    await screen.findByRole("list", { name: "Agent progress" });
    expect(api.count("POST /api/v1/complaints/c1/investigation/resume")).toBe(1);
    expect(api.count("POST /api/v1/complaints/c1/investigate")).toBe(0);
  });

  it("hides Resume once the resume limit is used", async () => {
    mockApi(common(investigation({ workflow_status: "failed", error_message: "boom", resume_count: 5 }), "failed"));
    open();
    await screen.findByText("The investigation could not finish");
    expect(screen.queryByRole("button", { name: /Resume from where it stopped/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Start over/ })).toBeInTheDocument();
  });

  it("cancels a paused investigation and reports an API refusal", async () => {
    const api = mockApi({
      ...common(investigation({ workflow_status: "awaiting_approval" })),
      "POST /api/v1/complaints/c1/investigation/cancel": { status: 409, json: { error: { code: "workflow_state_error", message: "Already finished" } } },
    });
    open();
    await userEvent.click(await screen.findByRole("button", { name: /Cancel investigation/ }));
    expect(await screen.findByText("Already finished")).toBeInTheDocument();
    expect(api.count("POST /api/v1/complaints/c1/investigation/cancel")).toBe(1);
  });

  it("shows a cancelled run with nothing submitted", async () => {
    mockApi(common(investigation({ workflow_status: "cancelled" }), "cancelled"));
    open();
    expect(await screen.findByText("This investigation was cancelled")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Cancel investigation/ })).toBeNull();
  });

  it("keeps AI findings, simulated sources and verification status distinguishable", async () => {
    mockApi(common(investigation({
      policy_result: { findings: [{ policy_type: "refund", title: "t", clause_excerpt: "Refunds within 10 days.", summary: "s", source: { title: "Refund policy", url: "https://example.com/p", source_type: "policy", retrieved_at: null, verification_status: "simulated", confidence: 0.6 }, confidence: 0.6, notes: [] }], conflicts_or_outdated: [], queries: [], sources: [], is_simulated: true, verification_status: "simulated" },
      rights_result: { findings: [{ concept: "c", provision: "Consumer Protection Act, 2019 - Section 2(47)", instrument: "CPA", why_it_may_apply: "May cover unfair trade practice.", limitations: "Pointer only.", source: { title: "CPA", url: "https://www.indiacode.nic.in/", source_type: "legal", retrieved_at: null, verification_status: "needs_verification", confidence: 0.5 }, verification_status: "needs_verification", confidence: 0.5, kb_id: "cpa-2-47" }], uncertainties: [], disclaimer: "General information, not legal advice.", verification_status: "needs_verification" },
    })));
    open();
    await userEvent.click(await screen.findByRole("tab", { name: "Policies" }));
    expect(await screen.findByText(/demo content from the mock search provider/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Rights" }));
    expect(await screen.findByText("Consumer Protection Act, 2019 - Section 2(47)")).toBeInTheDocument();
    expect(screen.getAllByText("Needs verification").length).toBeGreaterThan(0);
    expect(screen.getByText("Pointers, not legal advice")).toBeInTheDocument();
  });
});
