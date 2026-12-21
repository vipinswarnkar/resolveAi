import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { NewComplaintPage, wizardSchema } from "./NewComplaint";
import { USER, complaint, investigation, mockApi, renderApp, signIn } from "@/test/utils";

const valid = {
  title: "Refund refused for faulty headphones", company_name: "Acme Electronics Pvt Ltd", category: "defective_product",
  description: "The headphones stopped working within a week and the company refused a refund.", desired_resolution: "Full refund",
};

describe("wizard schema", () => {
  it("accepts a minimal valid complaint", () => expect(wizardSchema.safeParse(valid).success).toBe(true));
  it("rejects short, missing and future values", () => {
    const r = wizardSchema.safeParse({ ...valid, title: "abc", description: "too short", transaction_amount: "12abc", transaction_date: "2999-01-01" });
    expect(r.success).toBe(false);
    const fields = r.success ? [] : r.error.issues.map((i) => i.path[0]);
    expect(fields).toEqual(expect.arrayContaining(["title", "description", "transaction_amount", "transaction_date"]));
  });
  it("accepts amounts typed with Indian digit grouping", () => {
    expect(wizardSchema.safeParse({ ...valid, transaction_amount: "1,25,000.50" }).success).toBe(true);
  });
});

beforeEach(() => signIn());

async function fillThrough(stepsUntilEvidence = true) {
  const u = userEvent.setup();
  await u.type(screen.getByLabelText(/^Complaint title/), valid.title);
  await u.type(screen.getByLabelText(/^Company/), valid.company_name);
  await u.selectOptions(screen.getByLabelText(/^Category/), "defective_product");
  await u.click(screen.getByRole("button", { name: /Continue/ }));
  await u.type(screen.getByLabelText(/^What happened\*?$/), valid.description);
  await u.type(screen.getByLabelText(/^Amount paid/), "4999");
  await u.click(screen.getByRole("button", { name: /Continue/ }));
  await u.click(screen.getByRole("button", { name: /Continue/ }));
  await u.type(screen.getByLabelText(/^Outcome you want/), valid.desired_resolution);
  await u.click(screen.getByRole("button", { name: /Continue/ }));
  if (stepsUntilEvidence) return u;
  return u;
}

describe("new complaint wizard", () => {
  it("blocks each step until its required fields are valid", async () => {
    const api = mockApi({ "GET /api/v1/auth/me": USER });
    renderApp(<NewComplaintPage />);
    await userEvent.click(await screen.findByRole("button", { name: /Continue/ }));
    expect(await screen.findByText(/Give the complaint a short title/)).toBeInTheDocument();
    expect(screen.getByText("Choose a category", { selector: "p" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Progress" }).querySelector('[aria-current="step"]')).toHaveTextContent("The complaint");
    expect(api.calls.some((c) => c.key === "POST /api/v1/complaints")).toBe(false);
  });

  it("creates the complaint, uploads evidence, then starts the investigation, in that order", async () => {
    const api = mockApi({
      "GET /api/v1/auth/me": USER,
      "POST /api/v1/complaints": { status: 201, json: complaint() },
      "POST /api/v1/complaints/c1/evidence": { status: 201, json: { id: "e1" } },
      "POST /api/v1/complaints/c1/investigate": { status: 202, json: investigation() },
    });
    renderApp(<NewComplaintPage />, { url: "/complaints/new", path: "/complaints/new" });
    const u = await (async () => { await screen.findByLabelText(/^Complaint title/); return fillThrough(); })();
    await u.upload(screen.getByLabelText(/Choose files to upload/), new File(["Invoice Rs 4,999"], "invoice.txt", { type: "text/plain" }));
    expect(await screen.findByText("invoice.txt")).toBeInTheDocument();
    await u.click(screen.getByRole("button", { name: /Continue/ }));
    await u.click(screen.getByRole("button", { name: /Create and investigate/ }));
    await screen.findByTestId("elsewhere"); // navigated to the workspace

    const order = api.calls.map((c) => c.key).filter((k) => k.startsWith("POST"));
    expect(order).toEqual(["POST /api/v1/complaints", "POST /api/v1/complaints/c1/evidence", "POST /api/v1/complaints/c1/investigate"]);
    const created = api.calls.find((c) => c.key === "POST /api/v1/complaints")!.body as Record<string, unknown>;
    expect(created).toMatchObject({ title: valid.title, company_name: valid.company_name, transaction_amount: "4999", order_reference: null, desired_resolution: "Full refund" });
  });

  it("does not create a second complaint when a retry follows a failed upload", async () => {
    let uploads = 0;
    const api = mockApi({
      "GET /api/v1/auth/me": USER,
      "POST /api/v1/complaints": { status: 201, json: complaint() },
      "POST /api/v1/complaints/c1/evidence": () => (++uploads === 1 ? { status: 500, json: { error: { code: "server_error", message: "Storage unavailable" } } } : { status: 201, json: { id: "e1" } }),
      "POST /api/v1/complaints/c1/investigate": { status: 202, json: investigation() },
    });
    renderApp(<NewComplaintPage />, { url: "/complaints/new", path: "/complaints/new" });
    await screen.findByLabelText(/^Complaint title/);
    const u = await fillThrough();
    await u.upload(screen.getByLabelText(/Choose files to upload/), new File(["x"], "invoice.txt", { type: "text/plain" }));
    await u.click(screen.getByRole("button", { name: /Continue/ }));
    await u.click(screen.getByRole("button", { name: /Create and investigate/ }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Storage unavailable");
    expect(alert).toHaveTextContent("Your complaint was saved");
    await u.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByTestId("elsewhere");
    expect(api.count("POST /api/v1/complaints")).toBe(1);
    expect(api.count("POST /api/v1/complaints/c1/evidence")).toBe(2);
    expect(api.count("POST /api/v1/complaints/c1/investigate")).toBe(1);
  });
});
