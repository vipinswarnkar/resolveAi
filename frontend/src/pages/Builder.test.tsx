import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { BuilderPage } from "./Builder";
import { USER, complaint, eventsPage, investigation, mockApi, renderApp, signIn } from "@/test/utils";

const draft = (over = {}) => ({
  id: "d1", complaint_id: "c1", version: 1, draft_type: "company_complaint", content: "Subject: Complaint about Acme Electronics Pvt Ltd\n\nI request a refund of Rs 4,999.00.",
  origin: "ai", validation_status: "warn", validation_warnings: ["Legal references are unverified pointers, not legal advice."],
  references: { evidence: ["invoice.txt: Payment of Rs 4,999.00 is documented"], policy: [], legal: [{ provision: "Consumer Protection Act, 2019 - Section 2(47)", kb_id: "cpa-2-47", status: "needs_verification" }] },
  approved_at: null, created_at: "2026-02-01T10:00:00", ...over,
});

const routes = (d: unknown, status = "awaiting_approval") => ({
  "GET /api/v1/auth/me": USER,
  "GET /api/v1/complaints/c1": complaint(),
  "GET /api/v1/complaints/c1/investigation": investigation({ workflow_status: status }),
  "GET /api/v1/complaints/c1/draft": d,
  "GET /api/v1/complaints/c1/drafts": [d],
  "GET /api/v1/complaints/c1/submission": { status: 404, json: { error: { code: "not_found", message: "none" } } },
});
const open = () => renderApp(<BuilderPage />, { url: "/complaints/c1/builder", path: "/complaints/:id/builder" });

beforeEach(() => signIn());

describe("complaint builder", () => {
  it("shows the draft with its checks and what each part is based on", async () => {
    mockApi(routes(draft()));
    open();
    expect(await screen.findByDisplayValue(/Complaint about Acme Electronics Pvt Ltd/)).toBeInTheDocument();
    expect(screen.getByText("Legal references are unverified pointers, not legal advice.")).toBeInTheDocument();
    expect(screen.getByText("Consumer Protection Act, 2019 - Section 2(47)")).toBeInTheDocument();
    expect(screen.getByText("Needs verification")).toBeInTheDocument();
    expect(screen.getAllByText("AI-generated").length).toBeGreaterThan(0);
  });

  it("requires an explicit confirmation before approving, and approves only that draft", async () => {
    let approved = false;
    const api = mockApi({
      ...routes(draft()),
      "GET /api/v1/complaints/c1/draft": () => ({ json: draft(approved ? { approved_at: "2026-02-01T11:00:00" } : {}) }),
      "POST /api/v1/complaints/c1/approve-draft": () => { approved = true; return { json: { draft: draft({ approved_at: "2026-02-01T11:00:00" }), workflow_status: "approved" } }; },
    });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Approve draft" }));
    expect(api.count("POST /api/v1/complaints/c1/approve-draft")).toBe(0);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/does not send anything to the company or a portal/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve draft" }));
    await screen.findByText("Approved");
    expect(api.calls.find((c) => c.key === "POST /api/v1/complaints/c1/approve-draft")?.body).toEqual({ draft_id: "d1" });
  });

  it("blocks approval while the draft fails validation", async () => {
    mockApi(routes(draft({ validation_status: "fail", validation_warnings: ["Amount Rs 50,000 was not found in your records."] })));
    open();
    expect(await screen.findByText("Amount Rs 50,000 was not found in your records.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve draft" })).toBeDisabled();
    expect(screen.getByText("Blocked")).toBeInTheDocument();
  });

  it("requires edits to be saved (and re-checked) before approving", async () => {
    const api = mockApi({ ...routes(draft()), "PATCH /api/v1/complaints/c1/draft": { json: draft({ id: "d2", version: 2, origin: "user_edit" }) } });
    open();
    const box = await screen.findByLabelText("Draft text");
    await userEvent.type(box, " Thank you.");
    expect(screen.getByRole("button", { name: "Approve draft" })).toBeDisabled();
    expect(screen.getByText(/unsaved edits/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Save as new version/ }));
    expect((api.calls.find((c) => c.key === "PATCH /api/v1/complaints/c1/draft")!.body as { content: string }).content).toMatch(/Thank you\.$/);
  });

  it("does not offer approval when the workflow is not waiting for it", async () => {
    mockApi(routes(draft(), "running"));
    open();
    expect(await screen.findByRole("button", { name: "Approve draft" })).toBeDisabled();
  });

  it("offers to generate a draft when none exists", async () => {
    mockApi({ ...routes(null), "GET /api/v1/complaints/c1/draft": { status: 404, json: { error: { code: "not_found", message: "none" } } }, "GET /api/v1/complaints/c1/drafts": [] });
    open();
    expect(await screen.findByText("No draft yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate draft" })).toBeInTheDocument();
  });
});

describe("after approval the filing package appears without a reload", () => {
  it("re-fetches the submission when the background workflow finishes", async () => {
    signIn();
    let phase: "running" | "completed" = "running";
    const approved = { id: "d1", complaint_id: "c1", version: 1, draft_type: "company_grievance", content: "Dear Sir", origin: "ai", validation_status: "pass", validation_warnings: [], references: {}, approved_at: "2026-02-01T10:05:00", created_at: "2026-02-01T10:00:00" };
    const submission = { id: "s1", status: "prepared", channel: "company_support", reference_number: null, submission_date: null, preparation: { steps: ["Email the grievance officer"] }, is_simulated: true };
    mockApi({
      "GET /api/v1/auth/me": USER,
      "GET /api/v1/complaints/c1": complaint({ status: "investigating" }),
      "GET /api/v1/complaints/c1/draft": approved,
      "GET /api/v1/complaints/c1/drafts": [approved],
      "GET /api/v1/complaints/c1/investigation": () => ({ json: investigation({ workflow_status: phase }) }),
      "GET /api/v1/complaints/c1/investigation/events": eventsPage("running"),
      // the filing agent has not written the submission yet while the workflow is still running
      "GET /api/v1/complaints/c1/submission": () => (phase === "completed" ? { json: submission } : { status: 404, json: { error: { code: "not_found", message: "none" } } }),
    });
    renderApp(<BuilderPage />, { url: "/complaints/c1/builder", path: "/complaints/:id/builder" });
    await screen.findByText(/This version is approved and locked/);
    expect(screen.queryByText(/How to file:/)).not.toBeInTheDocument();
    phase = "completed";   // the background worker finishes; the page is still polling the investigation
    expect(await screen.findByText(/How to file:/, {}, { timeout: 6000 })).toBeInTheDocument();
  }, 15000);
});
