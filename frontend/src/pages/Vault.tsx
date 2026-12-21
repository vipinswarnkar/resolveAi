import { FolderLock, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useVault } from "@/api/hooks";
import { EVIDENCE_CATEGORIES } from "@/api/types";
import { EvidenceRow } from "@/components/domain/EvidenceItem";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton } from "@/components/ui/feedback";
import { Input, Select } from "@/components/ui/form";

export function VaultPage() {
  const { data, isPending, error } = useVault();
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");

  const groups = useMemo(() => {
    const m = new Map<string, { title: string; items: NonNullable<typeof data> }>();
    for (const e of data ?? []) {
      if (category && e.category !== category) continue;
      if (q && !`${e.original_filename} ${e.complaint_title} ${e.extracted_preview ?? ""}`.toLowerCase().includes(q.toLowerCase())) continue;
      const g = m.get(e.complaint_id) ?? { title: e.complaint_title, items: [] };
      g.items.push(e);
      m.set(e.complaint_id, g);
    }
    return [...m.entries()];
  }, [data, q, category]);

  return (
    <>
      <PageHeader title="Evidence vault" description="Every document you have uploaded, grouped by complaint. Files are private to your account." />
      <div className="mb-4 flex flex-wrap gap-3">
        <div className="relative min-w-52 flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-ink-400" aria-hidden />
          <Input aria-label="Search evidence" className="pl-9" placeholder="Search file name, complaint or text" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <Select aria-label="Filter by category" className="w-52" value={category} onChange={(e) => setCategory(e.target.value)}>
          <option value="">All categories</option>
          {EVIDENCE_CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
        </Select>
      </div>
      {error && <Alert tone="error" title="Could not load the vault">{error.message}</Alert>}
      {isPending && <Skeleton className="h-40" />}
      {data && groups.length === 0 && (
        <Card><EmptyState icon={FolderLock} title={data.length ? "No files match" : "Your vault is empty"}
          description={data.length ? "Try a different search or category." : "Upload documents from a complaint and they will appear here."}
          action={!data.length ? <Button asChild><Link to="/complaints/new">Start a complaint</Link></Button> : undefined} /></Card>
      )}
      <div className="space-y-6">
        {groups.map(([cid, g]) => (
          <section key={cid} aria-label={g.title}>
            <h2 className="mb-2 text-sm font-semibold"><Link className="hover:text-accent-600 hover:underline" to={`/complaints/${cid}`}>{g.title}</Link></h2>
            <Card><ul className="divide-y divide-line">{g.items.map((e) => <EvidenceRow key={e.id} item={e} />)}</ul></Card>
          </section>
        ))}
      </div>
    </>
  );
}
