import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { VaultPage } from "./Vault";
import { USER, mockApi, renderApp, signIn } from "@/test/utils";

const row = (i: number, over: Record<string, unknown> = {}) => ({
  id: `e${i}`, complaint_id: i % 2 ? "c1" : "c2", complaint_title: i % 2 ? "Refund refused" : "Late delivery",
  original_filename: `file-${i}.pdf`, mime_type: "application/pdf", file_size: 1000, category: "invoice",
  extraction_status: "completed", extracted_preview: null, extracted_info: null, meta: null, created_at: "2026-01-01T00:00:00Z", ...over,
});

function setup(handler: (q: URL) => { items: unknown[]; total: number }) {
  signIn();
  const seen: URL[] = [];
  const api = mockApi({
    "GET /api/v1/auth/me": USER,
    "GET /api/v1/evidence": ({ url }: { url: URL }) => { seen.push(url); const r = handler(url); return { json: r.items, headers: { "X-Total-Count": String(r.total) } }; },
  });
  renderApp(<VaultPage />);
  return { seen, api };
}

describe("Vault", () => {
  it("asks the server for one page at a time and groups the page by complaint", async () => {
    const { seen } = setup(() => ({ items: [row(1), row(2), row(3)], total: 45 }));
    expect(await screen.findByText("file-1.pdf")).toBeInTheDocument();
    expect(seen[0].searchParams.get("limit")).toBe("20");
    expect(seen[0].searchParams.get("offset")).toBe("0");
    expect(screen.getByRole("link", { name: "Refund refused" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Late delivery" })).toBeInTheDocument();
    expect(screen.getByText("Page 1 of 3 · 45 files")).toBeInTheDocument();
  });

  it("moves to the next page with the right offset", async () => {
    const { seen } = setup((u) => ({ items: [row(Number(u.searchParams.get("offset")) + 1)], total: 45 }));
    await screen.findByText("file-1.pdf");
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("file-21.pdf")).toBeInTheDocument();
    expect(seen.at(-1)!.searchParams.get("offset")).toBe("20");
  });

  it("searches on the server after the user pauses, and resets to page 1", async () => {
    const { seen } = setup((u) => ({ items: u.searchParams.get("q") ? [row(7)] : [row(1)], total: 1 }));
    await screen.findByText("file-1.pdf");
    await userEvent.type(screen.getByLabelText("Search evidence"), "invoice");
    await waitFor(() => expect(seen.at(-1)!.searchParams.get("q")).toBe("invoice"), { timeout: 2000 });
    expect(await screen.findByText("file-7.pdf")).toBeInTheDocument();
    expect(seen.at(-1)!.searchParams.get("offset")).toBe("0");
  });

  it("filters by category on the server", async () => {
    const { seen } = setup(() => ({ items: [row(1)], total: 1 }));
    await screen.findByText("file-1.pdf");
    await userEvent.selectOptions(screen.getByLabelText("Filter by category"), "warranty");
    await waitFor(() => expect(seen.at(-1)!.searchParams.get("category")).toBe("warranty"));
  });

  it("explains an empty vault and offers a way forward, and an empty search offers to clear", async () => {
    setup(() => ({ items: [], total: 0 }));
    expect(await screen.findByText("Your vault is empty")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start a complaint" })).toHaveAttribute("href", "/complaints/new");
    await userEvent.selectOptions(screen.getByLabelText("Filter by category"), "receipt");
    expect(await screen.findByText("No files match")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await screen.findByText("Your vault is empty")).toBeInTheDocument();
  });

  it("shows a readable error when loading fails", async () => {
    signIn();
    mockApi({ "GET /api/v1/auth/me": USER, "GET /api/v1/evidence": { status: 500, json: { error: { code: "boom", message: "Server trouble" } } } });
    renderApp(<VaultPage />);
    expect(await screen.findByText("Could not load the vault")).toBeInTheDocument();
    expect(screen.getByText("Server trouble")).toBeInTheDocument();
  });
});
