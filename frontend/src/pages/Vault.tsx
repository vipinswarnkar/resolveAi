import { FolderLock, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { VAULT_PAGE_SIZE, useVault } from "@/api/hooks";
import { EVIDENCE_CATEGORIES } from "@/api/types";
import { EvidenceRow } from "@/components/domain/EvidenceItem";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/form";
import { Pagination } from "@/components/ui/pagination";

export function VaultPage() {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(1);
  // Search is done by the server (over every file, not just the loaded page); wait for the user to pause typing.
  useEffect(() => {
    const t = setTimeout(() => { setQ(text.trim()); setPage(1); }, 300);
    return () => clearTimeout(t);
  }, [text]);
  const { data, isPending, error, isFetching } = useVault({ q: q || undefined, category: category || undefined, page });
  const items = data?.items;
  const filtered = !!(q || category);

  const groups = useMemo(() => {
    const m = new Map<string, { title: string; items: NonNullable<typeof items> }>();
    for (const e of items ?? []) {
      const g = m.get(e.complaint_id) ?? { title: e.complaint_title, items: [] };
      g.items.push(e);
      m.set(e.complaint_id, g);
    }
    return [...m.entries()];
  }, [items]);

  return (
    <>
      <PageHeader title="Evidence vault" description="Every document you have uploaded, grouped by complaint. Files are private to your account." />
      <div className="mb-4 flex flex-wrap gap-3">
        <div className="relative min-w-52 flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-ink-400" aria-hidden />
          <Input aria-label="Search evidence" className="pl-9" placeholder="Search file or complaint name" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <Select aria-label="Filter by category" className="w-52" value={category} onChange={(e) => { setCategory(e.target.value); setPage(1); }}>
          <option value="">All categories</option>
          {EVIDENCE_CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
        </Select>
      </div>
      {error && <Alert tone="error" title="Could not load the vault">{error.message}</Alert>}
      {isPending && <Skeleton className="h-40" />}
      {data && groups.length === 0 && (
        <Card><EmptyState icon={FolderLock} title={filtered ? "No files match" : "Your vault is empty"}
          description={filtered ? "Try a different search or category." : "Upload documents from a complaint and they will appear here."}
          action={filtered ? <Button variant="outline" onClick={() => { setText(""); setQ(""); setCategory(""); setPage(1); }}>Clear filters</Button>
            : <Button asChild><Link to="/complaints/new">Start a complaint</Link></Button>} /></Card>
      )}
      <div className={`space-y-6 ${isFetching && !isPending ? "opacity-70" : ""}`}>
        {groups.map(([cid, g]) => (
          <section key={cid} aria-label={g.title}>
            <h2 className="mb-2 text-sm font-semibold"><Link className="hover:text-accent-600 hover:underline" to={`/complaints/${cid}`}>{g.title}</Link></h2>
            <Card><ul className="divide-y divide-line">{g.items.map((e) => <EvidenceRow key={e.id} item={e} />)}</ul></Card>
          </section>
        ))}
      </div>
      {data && <Card className="mt-4"><Pagination page={page} pageSize={VAULT_PAGE_SIZE} total={data.total} noun="files" onPage={setPage} busy={isFetching} /></Card>}
    </>
  );
}
