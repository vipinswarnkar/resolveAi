import { CheckCircle2, Download, FileText, History, RefreshCw, Save, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, download } from "@/api/client";
import { useComplaint, useDraft, useDraftActions, useDrafts, useInvestigation, useSubmission } from "@/api/hooks";
import { DRAFT_TYPE_LABELS, type DraftReferences, asResult } from "@/api/types";
import { FilingPanel } from "@/components/domain/FilingPanel";
import { StatusBadge, VerificationBadge } from "@/components/domain/badges";
import { PageHeader } from "@/components/layout/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Alert, EmptyState, Skeleton } from "@/components/ui/feedback";
import { Field, Select, Textarea } from "@/components/ui/form";
import { formatDateTime } from "@/lib/utils";

const ORIGIN: Record<string, string> = { ai: "AI-generated", user_edit: "Edited by you" };

export function BuilderPage() {
  const { id = "" } = useParams();
  const complaint = useComplaint(id);
  const inv = useInvestigation(id);
  const draft = useDraft(id);
  const versions = useDrafts(id);
  const submission = useSubmission(id);
  const act = useDraftActions(id);

  const [text, setText] = useState("");
  const [loadedId, setLoadedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [type, setType] = useState("");
  const [confirm, setConfirm] = useState(false);

  // Load the server draft into the editor when a different version arrives; never clobber unsaved typing.
  useEffect(() => {
    if (draft.data && draft.data.id !== loadedId) { setText(draft.data.content); setLoadedId(draft.data.id); setType(draft.data.draft_type); }
  }, [draft.data, loadedId]);

  const d = draft.data;
  const dirty = !!d && text !== d.content;
  const approved = !!d?.approved_at;
  const failed = d?.validation_status === "fail";
  const status = inv.data?.workflow_status;
  const awaiting = status === "awaiting_approval";
  const refs = asResult<DraftReferences>(d?.references) ?? {};

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try { await fn(); } catch (e) { setError(e instanceof ApiError ? e.message : "Something went wrong. Please try again."); }
  };

  if (complaint.isPending || draft.isPending) return <Skeleton className="h-96" />;
  if (complaint.error) return <Alert tone="error" title="Complaint not found">{complaint.error.message}</Alert>;
  const c = complaint.data!;

  return (
    <>
      <PageHeader
        crumbs={[{ label: "My complaints", to: "/complaints" }, { label: c.title, to: `/complaints/${id}` }, { label: "Complaint builder" }]}
        title="Complaint builder"
        description="Review, edit and approve the draft. Nothing is submitted by ResolveAI."
        actions={<>{status && <StatusBadge status={status} />}</>}
      />
      {error && <Alert tone="error" className="mb-4">{error}</Alert>}

      {!d ? (
        <Card><EmptyState icon={FileText} title="No draft yet"
          description={inv.data ? "Generate a draft from the investigation findings." : "Run the investigation first so the draft can use your evidence and research."}
          action={inv.data
            ? <Button onClick={() => run(() => act.regenerate.mutateAsync({}))} loading={act.regenerate.isPending}>Generate draft</Button>
            : <Button asChild><Link to={`/complaints/${id}/investigation`}>Open investigation</Link></Button>} /></Card>
      ) : (
        <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
          <div className="min-w-0 space-y-6">
            <Card>
              <CardHeader>
                <div>
                  <CardTitle>{DRAFT_TYPE_LABELS[d.draft_type] ?? d.draft_type} · version {d.version}</CardTitle>
                  <CardDescription>{ORIGIN[d.origin] ?? d.origin} · {formatDateTime(d.created_at)}</CardDescription>
                </div>
                <div className="flex gap-2">
                  {approved && <Badge tone="success"><CheckCircle2 className="size-3" aria-hidden />Approved</Badge>}
                  {d.origin === "ai" && <VerificationBadge status="ai_generated" />}
                </div>
              </CardHeader>
              <CardContent className="space-y-3">
                <label htmlFor="draft-text" className="sr-only">Draft text</label>
                <Textarea id="draft-text" value={text} onChange={(e) => setText(e.target.value)} readOnly={approved}
                  className="min-h-[28rem] font-mono text-[13px] leading-relaxed" spellCheck />
                {approved && <p className="text-xs text-ink-500">This version is approved and locked. Generate or edit a new version to change it.</p>}
                <div className="flex flex-wrap items-center gap-2">
                  <Button variant="outline" onClick={() => run(() => act.save.mutateAsync(text))} disabled={!dirty || approved} loading={act.save.isPending}><Save />Save as new version</Button>
                  <Button variant="outline" onClick={() => run(() => download(`/complaints/${id}/draft/export`, `complaint-v${d.version}.pdf`, { format: "pdf", version: d.version }))}><Download />PDF</Button>
                  <Button variant="outline" onClick={() => run(() => download(`/complaints/${id}/draft/export`, `complaint-v${d.version}.txt`, { format: "txt", version: d.version }))}><Download />Text</Button>
                  <div className="flex-1" />
                  {!approved && (
                    <Button onClick={() => setConfirm(true)} disabled={dirty || failed || !awaiting} title={dirty ? "Save your edits first" : failed ? "Fix the validation errors first" : !awaiting ? "The workflow is not waiting for approval" : undefined}>
                      <ShieldCheck />Approve draft
                    </Button>
                  )}
                </div>
                {dirty && <p className="text-xs text-warn-600">You have unsaved edits. Save them to re-run the checks before approving.</p>}
              </CardContent>
            </Card>

            {approved && submission.data && <FilingPanel complaintId={id} submission={submission.data} />}
          </div>

          <aside className="space-y-6">
            <Card>
              <CardHeader><div><CardTitle>Checks</CardTitle><CardDescription>Deterministic checks on this exact text.</CardDescription></div>
                <Badge tone={d.validation_status === "pass" ? "success" : d.validation_status === "warn" ? "warn" : "danger"}>{d.validation_status === "pass" ? "Passed" : d.validation_status === "warn" ? "Review" : "Blocked"}</Badge></CardHeader>
              <CardContent className="space-y-2">
                {d.validation_warnings?.length ? d.validation_warnings.map((w, i) => <Alert key={i} tone={failed ? "error" : "warn"}>{w}</Alert>)
                  : <p className="text-sm text-ink-600">Every amount, date and legal reference traces back to your records or the research.</p>}
              </CardContent>
            </Card>

            <Card>
              <CardHeader><div><CardTitle>What this draft is based on</CardTitle></div></CardHeader>
              <CardContent className="space-y-4 text-sm">
                {refs.evidence?.length ? <div><p className="mb-1 text-xs font-medium text-ink-500">Your evidence</p><ul className="list-disc space-y-1 pl-5 text-ink-700">{refs.evidence.map((e, i) => <li key={i}>{e}</li>)}</ul></div> : null}
                {refs.policy?.length ? <div><p className="mb-1 text-xs font-medium text-ink-500">Company policy</p><ul className="space-y-2">{refs.policy.map((p, i) => <li key={i} className="space-y-1"><p className="text-ink-700">{p.title}</p><VerificationBadge status={p.status} /></li>)}</ul></div> : null}
                {refs.legal?.length ? <div><p className="mb-1 text-xs font-medium text-ink-500">Provisions cited</p><ul className="space-y-2">{refs.legal.map((l) => <li key={l.kb_id} className="space-y-1"><p className="text-ink-700">{l.provision}</p><VerificationBadge status={l.status ?? "needs_verification"} /></li>)}</ul></div> : null}
                {!refs.evidence?.length && !refs.policy?.length && !refs.legal?.length && <p className="text-ink-500">No references were recorded.</p>}
              </CardContent>
            </Card>

            {!approved && (
              <Card>
                <CardHeader><div><CardTitle>Regenerate</CardTitle><CardDescription>Create a new AI version, optionally of another type.</CardDescription></div></CardHeader>
                <CardContent className="space-y-3">
                  <Field label="Draft type" htmlFor="draft-type"><Select id="draft-type" value={type} onChange={(e) => setType(e.target.value)}>{Object.entries(DRAFT_TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
                  <Field label="What should change?" htmlFor="rev-note" hint="Optional."><Textarea id="rev-note" rows={2} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
                  <Button variant="outline" className="w-full" loading={act.regenerate.isPending}
                    onClick={() => run(async () => { await act.regenerate.mutateAsync({ draft_type: type || undefined, revision_note: note || undefined }); setLoadedId(null); setNote(""); })}>
                    <RefreshCw />Regenerate
                  </Button>
                </CardContent>
              </Card>
            )}

            {versions.data && versions.data.length > 1 && (
              <Card>
                <CardHeader><CardTitle><History className="mr-1.5 inline size-4 align-text-bottom" aria-hidden />Versions</CardTitle></CardHeader>
                <ul className="divide-y divide-line text-sm">
                  {versions.data.map((v) => (
                    <li key={v.id} className="flex items-center justify-between gap-2 px-5 py-2.5">
                      <span>v{v.version} · {ORIGIN[v.origin] ?? v.origin}{v.approved_at ? " · approved" : ""}</span>
                      <button className="text-xs font-medium text-accent-600 hover:underline" onClick={() => { setText(v.content); setLoadedId(v.id); setType(v.draft_type); }}>View</button>
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </aside>
        </div>
      )}

      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent title="Approve this draft?" description="Approval lets the workflow prepare filing guidance. It does not send anything to the company or a portal.">
          <ul className="mb-4 list-disc space-y-1 pl-5 text-sm text-ink-700">
            <li>You have read the draft and the facts in it are correct.</li>
            <li>You understand legal references are pointers that need verification.</li>
            <li>You will submit on the official channel yourself.</li>
          </ul>
          <div className="flex justify-end gap-2">
            <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
            <Button loading={act.approve.isPending} onClick={() => run(async () => { await act.approve.mutateAsync(d!.id); setConfirm(false); })}>Approve draft</Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
