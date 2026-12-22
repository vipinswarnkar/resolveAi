import { Button } from "@/components/ui/button";

/** Previous / Next with a "Page x of y · N items" label. Renders nothing when everything fits on one page. */
export function Pagination({ page, pageSize, total, noun = "items", onPage, busy }: {
  page: number; pageSize: number; total: number; noun?: string; onPage: (page: number) => void; busy?: boolean;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (total <= pageSize) return null;
  return (
    <nav aria-label="Pagination" className="flex items-center justify-between border-t border-line px-4 py-3 text-sm text-ink-600">
      <span aria-live="polite">Page {page} of {pages} · {total} {noun}</span>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" disabled={page <= 1 || busy} onClick={() => onPage(page - 1)}>Previous</Button>
        <Button variant="outline" size="sm" disabled={page >= pages || busy} onClick={() => onPage(page + 1)}>Next</Button>
      </div>
    </nav>
  );
}
