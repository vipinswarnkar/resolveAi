import { ArrowRight, FileText, Play, RefreshCw, Route, StopCircle } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "@/api/client";
import { useCancelInvestigation, useComplaint, useInvestigation, useInvestigationEvents, useResumeInvestigation, useStartInvestigation, useSubmitAnswers } from "@/api/hooks";
import type { MissingItem } from "@/api/types";
import { ActivityFeed, AgentPipeline, agentStates } from "@/components/domain/AgentPipeline";
import { AgentDetails } from "@/components/domain/AgentDetails";
import { AgentGraph } from "@/components/domain/AgentGraph";
import { DEMO_FRONTEND } from "@/demo/flag";
import { VerificationBadge, StatusBadge } from "@/components/domain/badges";
import { EligibilityFindings, EvidenceFindings, IntakeFindings, PolicyFindings, RightsFindings, useResults } from "@/components/domain/Findings";
import { PageHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, EmptyState, Skeleton, Spinner } from "@/components/ui/feedback";
import { Field, Textarea } from "@/components/ui/form";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { titleCase } from "@/lib/utils";

function MissingInfoForm({ complaintId, items }: { complaintId: string; items: MissingItem[] }) {
  const submit = useSubmitAnswers(complaintId);
  const { register, handleSubmit, formState: { errors } } = useForm<Record<string, string>>();
  const blocking = items.filter((i) => i.severity === "blocking");
  const shown = blocking.length ? blocking : items;
  const [error, setError] = useState<string | null>(null);

  const onSubmit = handleSubmit(async (v) => {
    setError(null);
    const answers = Object.fromEntries(Object.entries(v).filter(([, val]) => val?.trim()));
    try { await submit.mutateAsync(answers); } catch (e) { setError(e instanceof ApiError ? e.message : "Could not submit your answers."); }
  });

  return (
    <Card className="border-[#ecd29a]">
      <CardHeader className="bg-warn-50">
        <div><CardTitle>The agents need a little more from you</CardTitle>
          <CardDescription>The investigation is paused. Your answers are added to the complaint and the workflow resumes where it stopped.</CardDescription></div>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit} className="space-y-4" noValidate>
          {error && <Alert tone="error">{error}</Alert>}
          {shown.map((m) => (
            <Field key={m.field} label={m.question} htmlFor={`mi-${m.field}`} required={m.severity === "blocking"} error={errors[m.field]?.message as string | undefined}>
              <Textarea id={`mi-${m.field}`} rows={2} {...register(m.field, { required: m.severity === "blocking" ? "This answer is required to continue" : false })} />
            </Field>
          ))}
          <Button type="submit" loading={submit.isPending}>Submit and resume</Button>
        </form>
      </CardContent>
    </Card>
  );
}

export function InvestigationPage() {
  const { id = "" } = useParams();
  const complaint = useComplaint(id);
  const inv = useInvestigation(id);
  const running = !!inv.data && ["pending", "running"].includes(inv.data.workflow_status);
  const live = useInvestigationEvents(id, running, !!inv.data);
  const start = useStartInvestigation(id);
  const cancel = useCancelInvestigation(id);
  const resume = useResumeInvestigation(id);
  const [startError, setStartError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const results = useResults(inv.data);

  async function run() {
    setStartError(null);
    live.reset();
    try { await start.mutateAsync(); } catch (e) { setStartError(e instanceof ApiError ? e.message : "Could not start the investigation."); }
  }

  async function control(action: "cancel" | "resume") {
    setStartError(null);
    if (action === "resume") live.reset();
    try { await (action === "cancel" ? cancel : resume).mutateAsync(); }
    catch (e) { setStartError(e instanceof ApiError ? e.message : `Could not ${action} the investigation.`); }
  }

  if (complaint.isPending || inv.isPending) return <div className="space-y-4"><Skeleton className="h-10 w-80" /><Skeleton className="h-64" /></div>;
  if (complaint.error) return <Alert tone="error" title="Complaint not found">{complaint.error.message}</Alert>;

  const c = complaint.data!;
  const data = inv.data;
  const status = data?.workflow_status;
  const states = agentStates(data?.executions ?? [], live.data?.events ?? [], status, data?.current_agent);

  return (
    <>
      <PageHeader
        crumbs={[{ label: "My complaints", to: "/complaints" }, { label: c.title, to: `/complaints/${id}` }, { label: "Investigation" }]}
        title="Investigation workspace"
        description={`${c.company_name} · ${titleCase(c.category)}`}
        actions={<>
          {status && <StatusBadge status={status} />}
          {status && ["pending", "running", "needs_info", "awaiting_approval"].includes(status) && (
            <Button size="sm" variant="outline" onClick={() => control("cancel")} loading={cancel.isPending}
              disabled={!!data?.cancel_requested_at}>
              <StopCircle />{data?.cancel_requested_at ? "Stopping…" : "Cancel investigation"}
            </Button>
          )}
          {data?.is_simulated && <VerificationBadge status="simulated" />}
        </>}
      />
      {startError && <Alert tone="error" className="mb-4">{startError}</Alert>}
      {DEMO_FRONTEND && (
        <Alert tone="info" title="Simulated run (frontend-only demo)" className="mb-4">
          <p>This public demo has no backend. The agents' output was recorded from the real backend's mock-mode workflow and is revealed here on a schedule; the durations are scheduled, and LangGraph is not running in your browser. Research and legal pointers are simulated and need verification. Nothing is submitted anywhere.</p>
        </Alert>
      )}

      {!data ? (
        <Card><EmptyState icon={Play} title="This complaint has not been investigated yet"
          description="The agents will read your evidence, research the company's policies, and prepare a draft. You approve before anything is filed."
          action={<Button onClick={run} loading={start.isPending}><Play />Start investigation</Button>} /></Card>
      ) : (
        <>
        <Card className="mb-6">
          <CardHeader><div><CardTitle>Workflow</CardTitle><CardDescription>Who depends on whom, and where the run is now. Select an agent for its purpose, findings and structured result.</CardDescription></div>{running && <Spinner label="Running" />}</CardHeader>
          <CardContent><AgentGraph states={states} workflowStatus={status} onSelect={setSelected} /></CardContent>
        </Card>
        <AgentDetails agent={selected} onClose={() => setSelected(null)} states={states} investigation={data} eventCount={live.data?.events.length ?? 0} simulated={DEMO_FRONTEND || !!data.is_simulated} />
        <div className="grid gap-6 lg:grid-cols-[320px_1fr]">
          <div className="space-y-6">
            <Card>
              <CardHeader><div><CardTitle>Agents</CardTitle><CardDescription>{DEMO_FRONTEND ? "Status replayed from the recorded workflow." : "Live status from the workflow."}</CardDescription></div></CardHeader>
              <CardContent><AgentPipeline states={states} onSelect={setSelected} /></CardContent>
            </Card>
            {data.sources.length > 0 && (
              <Card>
                <CardHeader><CardTitle>Sources ({data.sources.length})</CardTitle></CardHeader>
                <ul className="max-h-80 divide-y divide-line overflow-y-auto">
                  {data.sources.map((s) => (
                    <li key={s.id} className="space-y-1 px-5 py-3 text-sm">
                      <p className="font-medium text-ink-900">{s.title}</p>
                      <VerificationBadge status={s.verification_status} />
                    </li>
                  ))}
                </ul>
              </Card>
            )}
          </div>

          <div className="min-w-0 space-y-6">
            {status === "needs_info" && <MissingInfoForm complaintId={id} items={(data.missing_information ?? []) as unknown as MissingItem[]} />}

            {status === "awaiting_approval" && (
              <Alert tone="success" title="Your draft is ready for review">
                <p>Nothing has been submitted. Read the draft, check what each statement is based on, edit it if you like, and approve it when you are satisfied.</p>
                <Button asChild size="sm" className="mt-2"><Link to={`/complaints/${id}/builder`}><FileText />Review the draft<ArrowRight /></Link></Button>
              </Alert>
            )}
            {status === "cancelled" && (
              <Alert tone="info" title="This investigation was cancelled">
                <p>Nothing was submitted. Your complaint is back to a draft; start a new investigation whenever you are ready.</p>
                <Button size="sm" variant="outline" className="mt-2" onClick={run} loading={start.isPending}><Play />Start a new investigation</Button>
              </Alert>
            )}
            {(status === "approved" || status === "completed") && (
              <Alert tone="success" title="Investigation complete">
                <Button asChild size="sm" variant="outline" className="mt-1"><Link to={`/tracker?complaint=${id}`}><Route />Open the resolution tracker</Link></Button>
              </Alert>
            )}
            {status === "failed" && (
              <Alert tone="error" title="The investigation could not finish">
                <p>{data.error_message ?? "An agent failed after several attempts."}</p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {(data.resume_count ?? 0) < 5 && (
                    <Button size="sm" onClick={() => control("resume")} loading={resume.isPending}><RefreshCw />Resume from where it stopped</Button>
                  )}
                  <Button size="sm" variant="outline" onClick={run} loading={start.isPending}>Start over</Button>
                </div>
              </Alert>
            )}

            <Card>
              <Tabs defaultValue="activity">
                <TabsList className="px-3">
                  <TabsTrigger value="activity">Activity</TabsTrigger>
                  <TabsTrigger value="intake">Profile</TabsTrigger>
                  <TabsTrigger value="evidence">Evidence</TabsTrigger>
                  <TabsTrigger value="policy">Policies</TabsTrigger>
                  <TabsTrigger value="rights">Rights</TabsTrigger>
                  <TabsTrigger value="route">Route</TabsTrigger>
                </TabsList>
                <CardContent>
                  <TabsContent value="activity"><ActivityFeed events={live.data?.events ?? []} /></TabsContent>
                  <TabsContent value="intake">{results.intake ? <IntakeFindings data={results.intake} /> : <Pending />}</TabsContent>
                  <TabsContent value="evidence">{results.evidence ? <EvidenceFindings data={results.evidence} /> : <Pending />}</TabsContent>
                  <TabsContent value="policy">{results.policy ? <PolicyFindings data={results.policy} /> : <Pending />}</TabsContent>
                  <TabsContent value="rights">{results.rights ? <RightsFindings data={results.rights} /> : <Pending />}</TabsContent>
                  <TabsContent value="route">{results.eligibility ? <EligibilityFindings data={results.eligibility} /> : <Pending />}</TabsContent>
                </CardContent>
              </Tabs>
            </Card>
          </div>
        </div>
        </>
      )}
    </>
  );
}

function Pending() {
  return <p className="py-6 text-center text-sm text-ink-500">This agent has not produced a result yet.</p>;
}
