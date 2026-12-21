import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { ComplaintDetailPage } from "./ComplaintDetail";
import { USER, complaint, investigation, mockApi, renderApp, signIn } from "@/test/utils";

const base = {
  "GET /api/v1/auth/me": USER,
  "GET /api/v1/complaints/c1": complaint(),
  "GET /api/v1/complaints/c1/evidence": [],
  "GET /api/v1/complaints/c1/timeline": [{ id: "t1", event_type: "complaint_created", description: "Complaint created", meta: null, created_at: "2026-02-01T10:00:00" }],
};
const open = () => renderApp(<ComplaintDetailPage />, { url: "/complaints/c1", path: "/complaints/:id" });

beforeEach(() => signIn());

describe("complaint details", () => {
  it("shows the complaint's facts and marks missing ones as not provided", async () => {
    mockApi({ ...base, "GET /api/v1/complaints/c1/investigation": { status: 404, json: { error: { code: "not_found", message: "none" } } } });
    open();
    expect(await screen.findByRole("heading", { name: "Refund refused for faulty headphones" })).toBeInTheDocument();
    expect(screen.getByText("OD123456789")).toBeInTheDocument();
    expect(screen.getByText(/4,999/)).toBeInTheDocument();
    expect(screen.getByText("Contacted company on").nextSibling).toHaveTextContent("Not provided");
    // not yet investigated: the primary action is to start
    expect(screen.getByRole("link", { name: /Investigate/ })).toHaveAttribute("href", "/complaints/c1/investigation");
    expect(screen.queryByRole("link", { name: /Draft/ })).not.toBeInTheDocument();
  });

  it("offers the draft once the workflow is waiting for approval", async () => {
    mockApi({ ...base, "GET /api/v1/complaints/c1/investigation": investigation() });
    open();
    expect(await screen.findByRole("link", { name: /Draft/ })).toHaveAttribute("href", "/complaints/c1/builder");
  });

  it("shows the timeline from the API", async () => {
    mockApi({ ...base, "GET /api/v1/complaints/c1/investigation": investigation() });
    open();
    await userEvent.click(await screen.findByRole("tab", { name: "Timeline" }));
    expect(await screen.findByText("Complaint created", { selector: "p" })).toBeInTheDocument();
  });

  it("requires confirmation before deleting and deletes via the API", async () => {
    const api = mockApi({ ...base, "GET /api/v1/complaints/c1/investigation": investigation(), "DELETE /api/v1/complaints/c1": { status: 204 } });
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(api.count("DELETE /api/v1/complaints/c1")).toBe(0);
    await userEvent.click(await screen.findByRole("button", { name: "Delete permanently" }));
    await screen.findByTestId("elsewhere");
    expect(api.count("DELETE /api/v1/complaints/c1")).toBe(1);
  });

  it("explains a missing complaint instead of crashing", async () => {
    mockApi({ "GET /api/v1/auth/me": USER, "GET /api/v1/complaints/c1": { status: 404, json: { error: { code: "not_found", message: "Complaint not found" } } }, "GET /api/v1/complaints/c1/evidence": [], "GET /api/v1/complaints/c1/timeline": [], "GET /api/v1/complaints/c1/investigation": { status: 404, json: { error: { code: "not_found", message: "x" } } } });
    open();
    expect(await screen.findByText("Complaint not found", { selector: "p" })).toBeInTheDocument();
  });
});
