import { Download, FileText, Image as ImageIcon, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { download } from "@/api/client";
import { useEvidenceActions, useEvidenceItem } from "@/api/hooks";
import { EVIDENCE_CATEGORIES, type Evidence } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Select } from "@/components/ui/form";
import { Alert, Spinner } from "@/components/ui/feedback";
import { formatBytes, formatDate, formatDateTime, formatINR, titleCase } from "@/lib/utils";

type IntelField = { value: string | number; page?: number | null; source_text?: string; confidence?: number; needs_review?: boolean };
type IntelLink = { field: string; status: "match" | "mismatch" | "not_found"; expected: string | number; extracted?: string | number; page?: number | null };
type Intel = {
  warnings?: string[]; missing?: string[]; document_type?: string; classification_confidence?: number;
  fields?: Record<string, IntelField>; links?: IntelLink[];
};

const FIELD_LABEL: Record<string, string> = {
  seller: "Seller", total_amount: "Total amount", invoice_number: "Invoice number", order_id: "Order reference", seller_gstin: "Seller GSTIN",
  document_date: "Document date", warranty_period: "Warranty", from: "From", to: "To", subject: "Subject", date: "Date",
};
const LINK_LABEL: Record<string, string> = { total_amount: "Amount", document_date: "Date", seller: "Company", order_id: "Order reference" };
const LINK_TONE = { match: "success", mismatch: "warn", not_found: "neutral" } as const;
const LINK_TEXT = { match: "Matches your complaint", mismatch: "Differs from your complaint", not_found: "Not found in this file" } as const;
const pct = (n?: number) => (n == null ? "unknown" : `${Math.round(n * 100)}%`);

/** What was read from the file and how it lines up with the complaint. Confidence is a guide to what to check first, not a probability. */
function IntelPanel({ intel }: { intel: Intel }) {
  const fields = Object.entries(intel.fields ?? {});
  const links = intel.links ?? [];
  if (!fields.length && !links.length) return null;
  return (
    <div className="space-y-3 text-sm">
      {fields.length > 0 && (
        <section aria-label="Values found in this file">
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-500">
            Read from this {intel.document_type?.replace(/_/g, " ") ?? "file"}{intel.classification_confidence != null ? ` (type confidence ${pct(intel.classification_confidence)})` : ""}
          </h3>
          <table className="w-full text-left text-xs">
            <thead className="text-ink-500"><tr><th scope="col" className="py-1 pr-2 font-medium">Field</th><th scope="col" className="py-1 pr-2 font-medium">Value</th><th scope="col" className="py-1 pr-2 font-medium">Page</th><th scope="col" className="py-1 font-medium">Confidence</th></tr></thead>
            <tbody className="divide-y divide-line">
              {fields.map(([k, f]) => (
                <tr key={k} title={f.source_text ? `From: ${f.source_text}` : undefined}>
                  <th scope="row" className="py-1 pr-2 font-medium text-ink-800">{FIELD_LABEL[k] ?? titleCase(k)}</th>
                  <td className="py-1 pr-2 text-ink-700">{k === "total_amount" ? formatINR(Number(f.value)) : String(f.value)}</td>
                  <td className="py-1 pr-2 text-ink-600">{f.page ?? "-"}</td>
                  <td className="py-1 text-ink-600">{pct(f.confidence)}{f.needs_review ? " · check" : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {links.length > 0 && (
        <section aria-label="Compared with your complaint">
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-ink-500">Compared with your complaint</h3>
          <ul className="space-y-1">
            {links.map((l) => (
              <li key={l.field} className="flex flex-wrap items-center gap-2 text-xs text-ink-700">
                <Badge tone={LINK_TONE[l.status]}>{LINK_TEXT[l.status]}</Badge>
                <span className="font-medium">{LINK_LABEL[l.field] ?? titleCase(l.field)}:</span>
                <span>you wrote {String(l.expected)}{l.status !== "not_found" ? `; the file says ${String(l.extracted)}${l.page ? ` (page ${l.page})` : ""}` : ""}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

const EXTRACT_TONE: Record<string, "success" | "warn" | "danger" | "neutral" | "info"> = {
  completed: "success", failed: "danger", pending: "neutral", processing: "info", unsupported: "warn",
};

export function EvidenceRow({ item, extra }: { item: Evidence; extra?: React.ReactNode }) {
  const { setCategory, reprocess, remove } = useEvidenceActions();
  const [open, setOpen] = useState(false);
  const [del, setDel] = useState(false);
  const detail = useEvidenceItem(open ? item.id : null);
  const Icon = item.mime_type.startsWith("image/") ? ImageIcon : FileText;
  const info = item.extracted_info;
  const meta = (item.meta ?? {}) as { security?: { pdf_active_content?: string[] }; warnings?: string[]; error?: string; intel?: Intel };
  const intel = meta.intel;
  const active = meta.security?.pdf_active_content ?? [];
  const warnings = [...new Set([
    ...(meta.warnings ?? []), ...(intel?.warnings ?? []),
    ...(active.length ? ["This PDF contains active content (scripts or embedded files). It was not run, but open it with care."] : []),
  ])];

  return (
    <li className="space-y-3 px-4 py-3">
      <div className="flex flex-wrap items-center gap-3">
        <Icon className="size-5 shrink-0 text-ink-400" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-ink-950">{item.original_filename}</p>
          <p className="text-xs text-ink-500">{formatBytes(item.file_size)} · added {formatDateTime(item.created_at)}{extra}</p>
        </div>
        <Badge tone={EXTRACT_TONE[item.extraction_status] ?? "neutral"}>Text: {titleCase(item.extraction_status)}</Badge>
        <Select aria-label={`Category of ${item.original_filename}`} className="h-8 w-44" value={item.category} onChange={(e) => setCategory.mutate({ id: item.id, category: e.target.value })}>
          {EVIDENCE_CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
        </Select>
        <div className="flex gap-1">
          <Button variant="ghost" size="sm" onClick={() => setOpen(true)}>Details</Button>
          <Button variant="ghost" size="icon" aria-label={`Download ${item.original_filename}`} onClick={() => download(`/evidence/${item.id}/download`, item.original_filename)}><Download /></Button>
          <Button variant="ghost" size="icon" aria-label={`Re-read ${item.original_filename}`} onClick={() => reprocess.mutate(item.id)} disabled={reprocess.isPending}><RefreshCw className={reprocess.isPending ? "animate-spin" : ""} /></Button>
          <Button variant="ghost" size="icon" aria-label={`Delete ${item.original_filename}`} onClick={() => setDel(true)}><Trash2 /></Button>
        </div>
      </div>
      {item.extraction_status === "processing" ? (
        <p className="pl-8 text-xs text-ink-600" role="status">Reading this file in the background. This page updates when it is done.</p>
      ) : null}
      {warnings.map((w) => <Alert key={w} tone="warn">{w}</Alert>)}
      {intel?.missing?.length ? (
        <p className="pl-8 text-xs text-ink-600">Not found in this {intel.document_type?.replace(/_/g, " ")}: {intel.missing.map((m) => m.replace(/_/g, " ")).join(", ")}. Nothing has been assumed.</p>
      ) : null}
      {info && (info.amounts?.length || info.dates?.length || info.order_ids?.length || info.companies?.length) ? (
        <p className="pl-8 text-xs text-ink-600">
          Found: {[info.amounts?.length ? `amounts ${info.amounts.map((a) => formatINR(a)).join(", ")}` : "", info.dates?.length ? `dates ${info.dates.map(formatDate).join(", ")}` : "",
            info.order_ids?.length ? `references ${info.order_ids.join(", ")}` : "", info.companies?.length ? `companies ${info.companies.join(", ")}` : ""].filter(Boolean).join(" · ")}
        </p>
      ) : null}

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent title={item.original_filename} description="Text read from this file. Check it against the original.">
          {intel ? <IntelPanel intel={intel} /> : null}
          {detail.isPending ? <Spinner label="Loading text" /> : detail.data?.extracted_text ? (
            <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md border border-line bg-surface p-3 text-xs leading-relaxed">{detail.data.extracted_text}</pre>
          ) : <Alert tone="warn">No text could be read from this file.</Alert>}
        </DialogContent>
      </Dialog>

      <Dialog open={del} onOpenChange={setDel}>
        <DialogContent title="Delete this file?" description="The file and its extracted text are removed permanently. Drafts already written are not changed.">
          <div className="flex justify-end gap-2">
            <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
            <Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate(item.id, { onSuccess: () => setDel(false) })}>Delete</Button>
          </div>
        </DialogContent>
      </Dialog>
    </li>
  );
}
