import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Evidence } from "@/api/types";
import { mockApi, renderApp, signIn } from "@/test/utils";
import { EvidenceRow } from "./EvidenceItem";

const item = (over: Partial<Evidence> = {}): Evidence => ({
  id: "e1", complaint_id: "c1", original_filename: "scan.pdf", mime_type: "application/pdf", file_size: 2048,
  category: "invoice", extraction_status: "completed", extracted_preview: null, extracted_info: null, meta: null,
  created_at: "2026-01-01T00:00:00Z", ...over,
} as Evidence);

function show(e: Evidence) {
  signIn();
  mockApi({});
  return renderApp(<ul><EvidenceRow item={e} /></ul>);
}

describe("EvidenceRow extraction feedback", () => {
  it("tells the user a large file is still being read", () => {
    show(item({ extraction_status: "processing" }));
    expect(screen.getByRole("status")).toHaveTextContent(/reading this file in the background/i);
  });

  it("shows OCR warnings once, without repeating duplicates", () => {
    const w = "Low OCR confidence (40%). Check every extracted value against the document.";
    show(item({ meta: { warnings: [w], intel: { warnings: [w, "Pages 3-5 were not read."], missing: [], document_type: "invoice" } } }));
    expect(screen.getAllByText(w)).toHaveLength(1);
    expect(screen.getByText("Pages 3-5 were not read.")).toBeInTheDocument();
  });

  it("lists fields that were not found and says nothing was assumed", () => {
    show(item({ meta: { intel: { missing: ["total_amount", "invoice_number"], document_type: "invoice", warnings: [] } } }));
    expect(screen.getByText(/not found in this invoice: total amount, invoice number\. nothing has been assumed/i)).toBeInTheDocument();
  });

  it("shows nothing extra for a clean file", () => {
    show(item({ meta: { warnings: [], intel: { missing: [], warnings: [], document_type: "invoice" } } }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByText(/not found in this/i)).not.toBeInTheDocument();
  });
});

describe("EvidenceRow document intelligence details", () => {
  const intel = {
    document_type: "invoice", classification_confidence: 0.95, warnings: [], missing: [],
    fields: {
      total_amount: { value: 4999, page: 1, source_text: "Grand Total: Rs 4,999.00", confidence: 0.9, needs_review: false },
      document_date: { value: "2025-01-15", page: 1, confidence: 0.4, needs_review: true },
    },
    links: [
      { field: "total_amount", status: "match", expected: 4999, extracted: 4999, page: 1 },
      { field: "seller", status: "mismatch", expected: "Zed Traders", extracted: "Acme Electronics", page: 1 },
      { field: "order_id", status: "not_found", expected: "OD1" },
    ],
  };

  it("shows each value with its page and confidence and flags the ones to check", async () => {
    const { container } = show(item({ meta: { intel } }));
    const { default: userEvent } = await import("@testing-library/user-event");
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(await screen.findByText(/read from this invoice \(type confidence 95%\)/i)).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /total amount .*90%/i })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /document date .*40% · check/i })).toBeInTheDocument();
    expect(container).toBeTruthy();
  });

  it("lists how the document compares with the complaint without hiding mismatches", async () => {
    show(item({ meta: { intel } }));
    const { default: userEvent } = await import("@testing-library/user-event");
    await userEvent.click(screen.getByRole("button", { name: "Details" }));
    expect(await screen.findByText("Matches your complaint")).toBeInTheDocument();
    expect(screen.getByText("Differs from your complaint")).toBeInTheDocument();
    expect(screen.getByText(/you wrote Zed Traders; the file says Acme Electronics \(page 1\)/)).toBeInTheDocument();
    expect(screen.getByText("Not found in this file")).toBeInTheDocument();
  });
});
