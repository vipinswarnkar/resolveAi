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
