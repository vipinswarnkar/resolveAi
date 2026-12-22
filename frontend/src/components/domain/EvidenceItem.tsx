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
  const meta = (item.meta ?? {}) as { security?: { pdf_active_content?: string[] }; warnings?: string[]; error?: string; intel?: { warnings?: string[]; missing?: string[]; document_type?: string } };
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
