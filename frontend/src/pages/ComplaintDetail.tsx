import { FileText, Pencil, Play, Route, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError } from "@/api/client";
import { useComplaint, useDeleteComplaint, useEvidence, useInvestigation, useTimeline, useUpdateComplaint } from "@/api/hooks";
import { StatusBadge } from "@/components/domain/badges";
import { EvidenceRow } from "@/components/domain/EvidenceItem";
import { EvidenceUploader } from "@/components/domain/EvidenceUploader";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Alert, EmptyState, Skeleton } from "@/components/ui/feedback";
import { Field, Input, Textarea } from "@/components/ui/form";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { formatDate, formatDateTime, formatINR, titleCase } from "@/lib/utils";

export function ComplaintDetailPage() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const complaint = useComplaint(id);
  const evidence = useEvidence(id);
  const timeline = useTimeline(id);
  const inv = useInvestigation(id);
  const update = useUpdateComplaint(id);
  const del = useDeleteComplaint();
  const [editing, setEditing] = useState(false);
  const [confirmDel, setConfirmDel] = useState(false);
  const [form, setForm] = useState({ title: "", description: "", desired_resolution: "" });
  const [error, setError] = useState<string | null>(null);

  if (complaint.isPending) return <div className="space-y-4"><Skeleton className="h-10 w-96" /><Skeleton className="h-64" /></div>;
  if (complaint.error) return <Alert tone="error" title="Complaint not found">{complaint.error.message} <Link className="underline" to="/complaints">Back to complaints</Link></Alert>;
  const c = complaint.data!;
  const investigated = !!inv.data;
  const status = inv.data?.workflow_status;

  function startEdit() { setForm({ title: c.title, description: c.description, desired_resolution: c.desired_resolution ?? "" }); setEditing(true); }
  async function save() {
    setError(null);
    try { await update.mutateAsync(form); setEditing(false); } catch (e) { setError(e instanceof ApiError ? e.message : "Could not save changes."); }
  }

  return (
    <>
      <PageHeader
        crumbs={[{ label: "My complaints", to: "/complaints" }, { label: c.title }]}
        title={c.title}
        description={`${c.company_name} · ${titleCase(c.category)}`}
        actions={<>
          <StatusBadge status={c.status} />
          {!investigated
            ? <Button asChild><Link to={`/complaints/${id}/investigation`}><Play />Investigate</Link></Button>
            : <Button asChild variant="outline"><Link to={`/complaints/${id}/investigation`}><Search />Investigation</Link></Button>}
          {status && ["awaiting_approval", "approved", "completed"].includes(status) && <Button asChild variant="outline"><Link to={`/complaints/${id}/builder`}><FileText />Draft</Link></Button>}
          <Button asChild variant="outline"><Link to={`/tracker?complaint=${id}`}><Route />Tracker</Link></Button>
        </>}
      />

      <Tabs defaultValue="overview">
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="evidence">Evidence {evidence.data ? `(${evidence.data.length})` : ""}</TabsTrigger>
          <TabsTrigger value="timeline">Timeline</TabsTrigger>
        </TabsList>

        <TabsContent value="overview">
          <Card>
            <CardHeader>
              <CardTitle>Complaint details</CardTitle>
              {!editing && <div className="flex gap-2"><Button variant="ghost" size="sm" onClick={startEdit}><Pencil />Edit</Button><Button variant="ghost" size="sm" onClick={() => setConfirmDel(true)}><Trash2 />Delete</Button></div>}
            </CardHeader>
            <CardContent>
              {editing ? (
                <div className="space-y-4">
                  {error && <Alert tone="error">{error}</Alert>}
                  <Field label="Title" htmlFor="e-title"><Input id="e-title" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
                  <Field label="What happened" htmlFor="e-desc"><Textarea id="e-desc" rows={6} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
                  <Field label="Outcome wanted" htmlFor="e-res"><Input id="e-res" value={form.desired_resolution} onChange={(e) => setForm({ ...form, desired_resolution: e.target.value })} /></Field>
                  <Alert tone="info">Changes apply to future investigations and drafts. Existing drafts are not rewritten.</Alert>
                  <div className="flex gap-2"><Button onClick={save} loading={update.isPending}>Save changes</Button><Button variant="ghost" onClick={() => setEditing(false)}>Cancel</Button></div>
                </div>
              ) : (
                <div className="space-y-5">
                  <p className="whitespace-pre-wrap text-sm leading-relaxed text-ink-800">{c.description}</p>
                  <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
                    {[["Product or service", c.product_or_service], ["Order reference", c.order_reference], ["Amount", c.transaction_amount ? formatINR(c.transaction_amount) : null],
                      ["Transaction date", c.transaction_date ? formatDate(c.transaction_date) : null], ["Contacted company on", c.prior_contact_date ? formatDate(c.prior_contact_date) : null],
                      ["Outcome wanted", c.desired_resolution], ["Created", formatDate(c.created_at)]].map(([k, v]) => (
                      <div key={k as string}><dt className="text-xs text-ink-500">{k}</dt><dd className="font-medium text-ink-900">{v || <span className="font-normal text-ink-400">Not provided</span>}</dd></div>
                    ))}
                  </dl>
                  {c.prior_contact_summary && <div><p className="text-xs text-ink-500">What happened when you contacted them</p><p className="text-sm text-ink-800">{c.prior_contact_summary}</p></div>}
                </div>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="evidence" className="space-y-4">
          <EvidenceUploader complaintId={id} />
          <Card>
            {evidence.data && evidence.data.length === 0
              ? <EmptyState icon={FileText} title="No evidence uploaded" description="Invoices, receipts, screenshots and emails make the complaint stronger." />
              : <ul className="divide-y divide-line">{evidence.data?.map((e) => <EvidenceRow key={e.id} item={e} />)}</ul>}
          </Card>
          {investigated && <Alert tone="info">New files are read immediately, but the investigation only uses them the next time it runs.</Alert>}
        </TabsContent>

        <TabsContent value="timeline">
          <Card>
            {timeline.data?.length ? (
              <ol className="divide-y divide-line">
                {timeline.data.map((e) => (
                  <li key={e.id} className="px-5 py-3"><p className="text-sm text-ink-900">{e.description}</p><p className="text-xs text-ink-500">{titleCase(e.event_type)} · {formatDateTime(e.created_at)}</p></li>
                ))}
              </ol>
            ) : <p className="px-5 py-8 text-center text-sm text-ink-500">No events yet.</p>}
          </Card>
        </TabsContent>
      </Tabs>

      <Dialog open={confirmDel} onOpenChange={setConfirmDel}>
        <DialogContent title="Delete this complaint?" description="The complaint, its evidence files, drafts and tracking history are permanently removed. This cannot be undone.">
          <div className="flex justify-end gap-2">
            <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
            <Button variant="danger" loading={del.isPending} onClick={() => del.mutate(id, { onSuccess: () => nav("/complaints") })}>Delete permanently</Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
