import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { TrackerPage } from "./Tracker";
import { USER, mockApi, renderApp, signIn } from "@/test/utils";

const TRACKER = {
  stage: "ready_to_file", channel: "nch", reference_number: null, submission_date: null, submission_status: "prepared", company_response: null,
  is_simulated: false, follow_ups: [], next_action: "File on the portal, then record the reference number here.", escalation_recommendation: null,
};
const COMPLAINTS = { items: [{ id: "c1", title: "Refund refused", status: "approved", company_name: "ShopCo", category: "refund_denied", updated_at: "2026-01-01T00:00:00Z", created_at: "2026-01-01T00:00:00Z" }], total: 1, page: 1, page_size: 100 };

function setup(submission: unknown = { status: 404, json: { error: { code: "not_found", message: "none" } } }) {
  signIn();
  const api = mockApi({
    "GET /api/v1/auth/me": USER,
    "GET /api/v1/complaints": COMPLAINTS,
    "GET /api/v1/complaints/c1/tracker": TRACKER,
    "GET /api/v1/complaints/c1/submission": submission,
    "POST /api/v1/complaints/c1/follow-ups": { status: 201, json: { id: "f1" } },
  });
  renderApp(<TrackerPage />, { url: "/tracker" });
  return api;
}

describe("Tracker forms never fail silently", () => {
  it("tells the user what is missing when 'Add reminder' is pressed with an empty note", async () => {
    const api = setup();
    await userEvent.click(await screen.findByRole("button", { name: /add reminder/i }));
    expect(await screen.findByText(/write what you want to be reminded about/i)).toBeInTheDocument();
    expect(api.count("POST /api/v1/complaints/c1/follow-ups")).toBe(0);
  });

  it("sends a reminder once a note is written", async () => {
    const api = setup();
    await userEvent.type(await screen.findByLabelText("Add a reminder"), "Call the nodal officer");
    await userEvent.click(screen.getByRole("button", { name: /add reminder/i }));
    await waitFor(() => expect(api.count("POST /api/v1/complaints/c1/follow-ups")).toBe(1));
    expect(api.calls.find((c) => c.key === "POST /api/v1/complaints/c1/follow-ups")!.body).toMatchObject({ kind: "reminder", note: "Call the nodal officer" });
  });

  it("explains an empty 'Save update' instead of doing nothing", async () => {
    const api = setup({ id: "s1", status: "submitted", channel: "nch", reference_number: "NCH1", submission_date: "2026-01-02" });
    await userEvent.click(await screen.findByRole("button", { name: /save update/i }));
    expect(await screen.findByText(/choose a new status or write the company's response/i)).toBeInTheDocument();
    expect(api.calls.some((c) => c.key.startsWith("PATCH"))).toBe(false);
  });
});
