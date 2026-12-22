import { ArrowDown, ArrowUp, FilePlus2, Scale, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useComplaints } from "@/api/hooks";
import { CATEGORIES, COMPLAINT_STATUSES } from "@/api/types";
import { StatusBadge } from "@/components/domain/badges";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/form";
import { Pagination } from "@/components/ui/pagination";
import { formatDate, formatINR, titleCase } from "@/lib/utils";

const PAGE_SIZE = 10;

export function ComplaintsPage() {
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const status = params.get("status") ?? "";
  const category = params.get("category") ?? "";
  const sort = params.get("sort") ?? "updated_at";
  const order = (params.get("order") ?? "desc") as "asc" | "desc";
  const page = Number(params.get("page") ?? 1);

  // Debounce typing so the API is queried once the user pauses, not on every keystroke.
  const [text, setText] = useState(q);
  useEffect(() => {
    const t = setTimeout(() => { if (text !== q) set({ q: text, page: "1" }); }, 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text]);

  function set(patch: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) { if (v) next.set(k, v); else next.delete(k); }
    setParams(next, { replace: true });
  }

  const { data, isPending, error, isFetching } = useComplaints({ q: q || undefined, status: status || undefined, category: category || undefined, sort, order, page, page_size: PAGE_SIZE });
  const filtered = !!(q || status || category);

  function sortBy(col: string) {
    set({ sort: col, order: sort === col && order === "desc" ? "asc" : "desc", page: "1" });
  }
  // A plain render helper (not a component) so it is not re-created as a new component type on every render.
  const sortHead = (col: string, label: string, className = "") => (
    <th scope="col" className={`px-4 py-2.5 font-medium ${className}`} aria-sort={sort === col ? (order === "asc" ? "ascending" : "descending") : "none"}>
      <button className="inline-flex items-center gap-1 hover:text-ink-900" onClick={() => sortBy(col)}>
        {label}{sort === col && (order === "asc" ? <ArrowUp className="size-3" aria-hidden /> : <ArrowDown className="size-3" aria-hidden />)}
      </button>
    </th>
  );

  return (
    <>
      <PageHeader title="My complaints" description="Every complaint you have started, with its current stage."
        actions={<Button asChild><Link to="/complaints/new"><FilePlus2 />New complaint</Link></Button>} />

      <Card>
        <div className="flex flex-wrap gap-3 border-b border-line p-4">
          <div className="relative min-w-52 flex-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-ink-400" aria-hidden />
            <Input aria-label="Search complaints" placeholder="Search title or company" className="pl-9" value={text} onChange={(e) => setText(e.target.value)} />
          </div>
          <Select aria-label="Filter by status" className="w-44" value={status} onChange={(e) => set({ status: e.target.value, page: "1" })}>
            <option value="">All statuses</option>
            <option value="active">Active (all open)</option>
            {COMPLAINT_STATUSES.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
          </Select>
          <Select aria-label="Filter by category" className="w-52" value={category} onChange={(e) => set({ category: e.target.value, page: "1" })}>
            <option value="">All categories</option>
            {CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
          </Select>
        </div>

        {error && <div className="p-4"><Alert tone="error" title="Could not load complaints">{error.message}</Alert></div>}
        {isPending && <div className="space-y-2 p-4">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-10" />)}</div>}

        {data && data.items.length === 0 && (
          <EmptyState icon={Scale} title={filtered ? "No complaints match these filters" : "No complaints yet"}
            description={filtered ? "Try clearing a filter or searching for something else." : "Start one to have the agents investigate it."}
            action={filtered ? <Button variant="outline" onClick={() => { setText(""); setParams({}, { replace: true }); }}>Clear filters</Button> : <Button asChild><Link to="/complaints/new">New complaint</Link></Button>} />
        )}

        {data && data.items.length > 0 && (
          <div className={`overflow-x-auto ${isFetching ? "opacity-70" : ""}`}>
            <table className="w-full text-sm">
              <thead className="border-b border-line bg-surface text-left text-xs text-ink-500">
                <tr>
                  {sortHead("title", "Complaint")}
                  <th scope="col" className="px-4 py-2.5 font-medium">Category</th>
                  {sortHead("transaction_amount", "Amount", "text-right")}
                  <th scope="col" className="px-4 py-2.5 font-medium">Status</th>
                  {sortHead("updated_at", "Updated")}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {data.items.map((c) => (
                  <tr key={c.id} className="hover:bg-surface">
                    <td className="px-4 py-3">
                      <Link to={`/complaints/${c.id}`} className="font-medium text-ink-950 hover:text-accent-600 hover:underline">{c.title}</Link>
                      <p className="text-xs text-ink-500">{c.company_name}</p>
                    </td>
                    <td className="px-4 py-3 text-ink-600">{titleCase(c.category)}</td>
                    <td className="px-4 py-3 text-right tabular-nums text-ink-700">{c.transaction_amount ? formatINR(c.transaction_amount) : "—"}</td>
                    <td className="px-4 py-3"><StatusBadge status={c.status} /></td>
                    <td className="px-4 py-3 text-ink-600">{formatDate(c.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {data && <Pagination page={page} pageSize={PAGE_SIZE} total={data.total} noun="complaints" onPage={(p) => set({ page: String(p) })} busy={isFetching} />}
      </Card>
    </>
  );
}
