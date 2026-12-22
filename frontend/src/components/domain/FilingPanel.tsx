import { Check, ExternalLink, FlaskConical, ListChecks } from "lucide-react";
import { useState } from "react";
import { ApiError } from "@/api/client";
import { useSubmissionActions } from "@/api/hooks";
import { CHANNEL_LABELS, type FilingPreparation, type Submission, asResult } from "@/api/types";
import { Alert } from "@/components/ui/feedback";
import { DEMO_FRONTEND } from "@/demo/flag";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Textarea } from "@/components/ui/form";
import { formatDate } from "@/lib/utils";
import { VerificationBadge } from "./badges";

/**
 * Guided filing: the app prepares what to submit and where, the USER submits it on the official channel and then
 * records the reference number here. No government portal is contacted by ResolveAI.
 */
export function FilingPanel({ complaintId, submission }: { complaintId: string; submission: Submission }) {
  const prep = asResult<FilingPreparation>(submission.preparation) ?? {};
  const actions = useSubmissionActions(complaintId);
  const recorded = submission.status !== "prepared";
  const [ref, setRef] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function record() {
    setError(null);
    if (!ref.trim()) { setError("Enter the reference or acknowledgement number you received."); return; }
    try { await actions.record.mutateAsync({ channel: submission.channel, reference_number: ref.trim(), submission_date: date, notes: notes || undefined }); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Could not save the reference."); }
  }

  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>How to file: {CHANNEL_LABELS[submission.channel] ?? submission.channel}</CardTitle>
          <CardDescription>Your approved draft is ready. You submit it yourself, then record the reference here.</CardDescription>
        </div>
        {submission.is_simulated && <VerificationBadge status="simulated" />}
      </CardHeader>
      <CardContent className="space-y-5">
        {submission.is_simulated && <Alert tone="sim">{prep.note || "This guidance was produced in mock mode. No real submission exists."}</Alert>}
        {DEMO_FRONTEND && <Alert tone="sim" title="Filing preparation only">No actual government portal submission is performed by this demo and no filing confirmation exists. The steps below are guidance you would follow yourself on the official portal.</Alert>}
        {prep.portal_url && (
          <p className="text-sm">Official channel:{" "}
            <a className="inline-flex items-center gap-1 font-medium text-accent-600 hover:underline" href={prep.portal_url} target="_blank" rel="noopener noreferrer">{prep.portal_name ?? prep.portal_url}<ExternalLink className="size-3" aria-hidden /></a>
          </p>
        )}
        {prep.steps && prep.steps.length > 0 && (
          <ol className="list-decimal space-y-1.5 pl-5 text-sm text-ink-800">{prep.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
        )}
        {prep.checklist && prep.checklist.length > 0 && (
          <div>
            <p className="mb-1 flex items-center gap-1.5 text-xs font-medium text-ink-500"><ListChecks className="size-3.5" aria-hidden />Keep ready</p>
            <ul className="space-y-1 text-sm text-ink-700">{prep.checklist.map((c, i) => <li key={i}>{c.label}{c.required ? "" : " (optional)"}</li>)}</ul>
          </div>
        )}
        {prep.warnings?.map((w, i) => <Alert key={i} tone="warn">{w}</Alert>)}
        {prep.follow_up_plan && prep.follow_up_plan.length > 0 && (
          <div><p className="mb-1 text-xs font-medium text-ink-500">Suggested follow-ups</p>
            <ul className="list-disc space-y-1 pl-5 text-sm text-ink-700">{prep.follow_up_plan.map((f, i) => <li key={i}>After {f.after_days} days: {f.action}</li>)}</ul></div>
        )}

        <div className="border-t border-line pt-4">
          {recorded ? (
            <Alert tone="success" title="Submission recorded">
              Reference <strong>{submission.reference_number}</strong>{submission.submission_date ? ` on ${formatDate(submission.submission_date)}` : ""}.
              Track the outcome in the resolution tracker.
            </Alert>
          ) : (
            <div className="space-y-3">
              <p className="text-sm font-medium text-ink-950">After you have submitted</p>
              {error && <Alert tone="error">{error}</Alert>}
              <div className="grid gap-3 sm:grid-cols-2">
                <Field label="Reference or acknowledgement number" htmlFor="ref"><Input id="ref" value={ref} onChange={(e) => setRef(e.target.value)} /></Field>
                <Field label="Date submitted" htmlFor="sub-date"><Input id="sub-date" type="date" value={date} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setDate(e.target.value)} /></Field>
              </div>
              <Field label="Notes" htmlFor="sub-notes"><Textarea id="sub-notes" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} /></Field>
              <div className="flex flex-wrap gap-2">
                <Button onClick={record} loading={actions.record.isPending}><Check />Record my submission</Button>
                {submission.is_simulated && !DEMO_FRONTEND && (
                  <Button variant="outline" onClick={() => actions.simulate.mutate()} loading={actions.simulate.isPending} title="Creates a clearly labelled demo reference. Nothing is sent anywhere.">
                    <FlaskConical />Simulate a submission (demo only)
                  </Button>
                )}
              </div>
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
