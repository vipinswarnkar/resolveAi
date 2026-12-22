import { CalendarClock, Check, Plus, Route } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError } from "@/api/client";
import { useComplaints, useFollowUpActions, useSubmission, useSubmissionActions, useTracker } from "@/api/hooks";
import { CHANNEL_LABELS } from "@/api/types";
import { VerificationBadge } from "@/components/domain/badges";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton } from "@/components/ui/feedback";
import { Field, Input, Select, Textarea } from "@/components/ui/form";
import { cn, formatDate, titleCase } from "@/lib/utils";
import { DEMO_FRONTEND } from "@/demo/flag";

const PATH = [
  { key: "investigating", label: "Investigating" },
  { key: "awaiting_approval", label: "Your approval" },
  { key: "ready_to_file", label: "Ready to file" },
  { key: "filed", label: "Filed" },
  { key: "company_responded", label: "Company replied" },
  { key: "escalated", label: "Escalated" },
  { key: "resolved", label: "Resolved" },
];
const SUB_STATUSES = ["submitted", "acknowledged", "company_responded", "escalated", "resolved", "rejected"];

function Detail({ id }: { id: string }) {
  const tracker = useTracker(id);
  const submission = useSubmission(id);
  const subActions = useSubmissionActions(id);
  const fu = useFollowUpActions(id);
  const [note, setNote] = useState("");
  const [due, setDue] = useState("");
  const [resp, setResp] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);

  if (tracker.isPending) return <Skeleton className="h-72" />;
  if (tracker.error) return <Alert tone="error">{tracker.error.message}</Alert>;
  const t = tracker.data!;
  const idx = PATH.findIndex((p) => p.key === t.stage);
  const recorded = !!submission.data && submission.data.status !== "prepared";
  const today = new Date().toISOString().slice(0, 10);

  const guard = async (fn: () => Promise<unknown>) => {
    setError(null);
    try { await fn(); } catch (e) { setError(e instanceof ApiError ? e.message : "Something went wrong."); }
  };

  return (
    <div className="space-y-6">
      {error && <Alert tone="error">{error}</Alert>}
      <Card>
        <CardHeader><div><CardTitle>Where this complaint stands</CardTitle><CardDescription>Current stage: {titleCase(t.stage)}</CardDescription></div>{t.is_simulated && <VerificationBadge status="simulated" />}</CardHeader>
        <CardContent className="space-y-5">
          <ol className="flex flex-wrap gap-2" aria-label="Stages">
            {PATH.map((p, i) => (
              <li key={p.key} aria-current={i === idx ? "step" : undefined}
                className={cn("rounded-full border px-3 py-1 text-xs font-medium", i === idx ? "border-accent-500 bg-accent-50 text-accent-700" : i < idx ? "border-line bg-surface-2 text-ink-700" : "border-line text-ink-400")}>
                {i < idx && <Check className="mr-1 inline size-3" aria-hidden />}{p.label}
              </li>
            ))}
          </ol>
          {DEMO_FRONTEND && (
            <Alert tone="sim" title="Tracking in the demo">
              No actual government portal submission is performed here, and no filing confirmation is ever created. Everything on this page is saved in this browser only. You can record a reference of your own to see how tracking would continue.
            </Alert>
          )}
          <Alert tone="info" title="Next action">{t.next_action}</Alert>
          {t.escalation_recommendation && <Alert tone="warn" title="If this is not resolved">{t.escalation_recommendation}</Alert>}
          <dl className="grid gap-3 text-sm sm:grid-cols-4">
            {[["Channel", t.channel ? CHANNEL_LABELS[t.channel] ?? t.channel : null], ["Reference", t.reference_number], ["Submitted", t.submission_date ? formatDate(t.submission_date) : null], ["Status", t.submission_status ? titleCase(t.submission_status) : null]]
              .map(([k, v]) => <div key={k as string}><dt className="text-xs text-ink-500">{k}</dt><dd className="font-medium">{v || <span className="font-normal text-ink-400">Not yet</span>}</dd></div>)}
          </dl>
          {t.company_response && <div><p className="text-xs text-ink-500">Company response you recorded</p><p className="whitespace-pre-wrap text-sm">{t.company_response}</p></div>}
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><div><CardTitle>Follow-ups and reminders</CardTitle><CardDescription>Things to do and when.</CardDescription></div></CardHeader>
          <CardContent className="space-y-4">
            {t.follow_ups.length === 0 ? <p className="text-sm text-ink-500">No follow-ups yet. File first, or add your own reminder below.</p> : (
              <ul className="space-y-2">
                {t.follow_ups.map((f) => {
                  const overdue = !f.completed && !!f.due_date && f.due_date < today;
                  return (
                    <li key={f.id} className="flex items-start gap-3 rounded-md border border-line px-3 py-2">
                      <input type="checkbox" className="mt-1 size-4 accent-[#2f58b8]" checked={f.completed} aria-label={`Mark done: ${f.note}`} onChange={(e) => guard(() => fu.toggle.mutateAsync({ id: f.id, completed: e.target.checked }))} />
                      <div className="min-w-0 flex-1">
                        <p className={cn("text-sm", f.completed && "text-ink-400 line-through")}>{f.note}</p>
                        <p className={cn("text-xs", overdue ? "font-medium text-bad-600" : "text-ink-500")}>{titleCase(f.kind)}{f.due_date ? ` · due ${formatDate(f.due_date)}` : ""}{overdue ? " · overdue" : ""}</p>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
            <form className="space-y-3 border-t border-line pt-4" onSubmit={(e) => { e.preventDefault(); if (!note.trim()) { setError("Write what you want to be reminded about first."); return; } guard(async () => { await fu.add.mutateAsync({ kind: "reminder", note: note.trim(), due_date: due || null }); setNote(""); setDue(""); }); }}>
              <Field label="Add a reminder" htmlFor="fu-note"><Input id="fu-note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Call the nodal officer" /></Field>
              <Field label="Due date" htmlFor="fu-due"><Input id="fu-due" type="date" className="sm:max-w-48" value={due} onChange={(e) => setDue(e.target.value)} /></Field>
              <Button type="submit" variant="outline" size="sm" loading={fu.add.isPending}><Plus />Add reminder</Button>
            </form>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><div><CardTitle>Record an update</CardTitle><CardDescription>Keep the outcome of what happens after you file.</CardDescription></div></CardHeader>
          <CardContent>
            {!recorded ? (
              <Alert tone="info">Record your submission first (in the complaint builder, after approving the draft) and you can log company responses here. <Link className="font-medium underline" to={`/complaints/${id}/builder`}>Open the builder</Link></Alert>
            ) : (
              <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); const body: { status?: string; company_response?: string } = {}; if (status) body.status = status; if (resp.trim()) body.company_response = resp.trim(); if (!Object.keys(body).length) { setError("Choose a new status or write the company's response first."); return; } guard(async () => { await subActions.update.mutateAsync(body); setResp(""); setStatus(""); }); }}>
                <Field label="Status" htmlFor="sub-status"><Select id="sub-status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">No change</option>{SUB_STATUSES.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}</Select></Field>
                <Field label="Company's response" htmlFor="sub-resp" hint="Paste or summarise what they said."><Textarea id="sub-resp" rows={4} value={resp} onChange={(e) => setResp(e.target.value)} /></Field>
                <Button type="submit" loading={subActions.update.isPending}><CalendarClock />Save update</Button>
              </form>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

export function TrackerPage() {
  const [params, setParams] = useSearchParams();
  const list = useComplaints({ sort: "updated_at", order: "desc", page_size: 100 });
  const selected = params.get("complaint") ?? list.data?.items[0]?.id ?? "";

  return (
    <>
      <PageHeader title="Resolution tracker" description="Follow a complaint from approval to outcome, with reminders for what to do next." />
      {list.isPending && <Skeleton className="h-20" />}
      {list.data && list.data.items.length === 0 && (
        <Card><EmptyState icon={Route} title="Nothing to track yet" description="Once you have a complaint, its stage, reference number and follow-ups appear here."
          action={<Button asChild><Link to="/complaints/new">Start a complaint</Link></Button>} /></Card>
      )}
      {list.data && list.data.items.length > 0 && (
        <div className="space-y-6">
          <div className="max-w-xl">
            <Field label="Complaint" htmlFor="tracker-complaint">
              <Select id="tracker-complaint" value={selected} onChange={(e) => setParams({ complaint: e.target.value })}>
                {list.data.items.map((c) => <option key={c.id} value={c.id}>{c.title} — {c.company_name}</option>)}
              </Select>
            </Field>
          </div>
          {selected && <Detail key={selected} id={selected} />}
        </div>
      )}
    </>
  );
}
