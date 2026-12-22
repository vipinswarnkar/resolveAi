import { ArrowRight, CheckCircle2, Circle, Compass, FlaskConical, Loader2, Server } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError } from "@/api/client";
import { useDemoInfo, useServerWake, type DemoScenario } from "@/api/demo";
import { useComplaints, useDraft, useInvestigation } from "@/api/hooks";
import { useAuth } from "@/auth/AuthContext";
import { DemoBanner } from "@/components/layout/DemoBanner";
import { Logo } from "@/components/layout/Logo";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, Skeleton, Spinner } from "@/components/ui/feedback";
import { titleCase } from "@/lib/utils";
import { DEMO_FRONTEND } from "@/demo/flag";

/** True once `active` has been true for `ms` milliseconds (used to explain a slow first request). */
function useAfter(active: boolean, ms: number) {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!active) return;
    const t = setTimeout(() => setLate(true), ms);
    return () => { clearTimeout(t); setLate(false); };
  }, [active, ms]);
  return active && late;
}

export function WakeNotice({ className }: { className?: string }) {
  if (DEMO_FRONTEND) return null; // nothing to wake: there is no server
  return <WakeNoticeInner className={className} />;
}

function WakeNoticeInner({ className }: { className?: string }) {
  const wake = useServerWake();
  const slow = useAfter(wake.isPending, 2500);
  if (wake.isError) {
    return <Alert tone="warn" title="The demo server is not answering" >
      <p className={className}>It runs on a free plan that sleeps when idle and can take a minute to start. <button className="underline" onClick={() => void wake.refetch()}>Try again</button>.</p>
    </Alert>;
  }
  if (!slow || !wake.isPending) return null;
  return (
    <Alert tone="info" title="Waking up the free server">
      <p className={className}><Server className="mr-1 inline size-3.5 align-text-bottom" aria-hidden />
        The demo runs on a free plan that sleeps when nobody is using it. The first visit can take up to a minute; after that it is fast.</p>
    </Alert>
  );
}

function ScenarioPicker() {
  const { startDemo } = useAuth();
  const info = useDemoInfo();
  const nav = useNavigate();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const slow = useAfter(!!busy, 3000);

  async function start(scenario: DemoScenario) {
    setError(null);
    setBusy(scenario.key);
    try {
      const id = await startDemo(scenario.key);
      nav(`/complaints/${id}`);
    } catch (e) {
      setBusy(null);
      setError(e instanceof ApiError ? e.message : "Could not reach the demo server. Please try again in a moment.");
    }
  }

  if (info.isPending) return <div className="space-y-3"><Skeleton className="h-24" /><Skeleton className="h-24" /></div>;
  if (info.isError) return <Alert tone="error" title="Could not load the demo">{info.error instanceof ApiError ? info.error.message : "The server did not respond."}</Alert>;
  if (!info.data.enabled) {
    return <Alert tone="info" title="This is not the public demo">
      The guest demo is switched on with <code>DEMO_MODE=true</code> on the server. You can still <Link className="underline" to="/register">create an account</Link>.
    </Alert>;
  }
  const d = info.data;
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-600">
        {DEMO_FRONTEND
          ? <>Pick a sample complaint, or <Link className="underline" to="/complaints/new">enter your own</Link> (the closest sample's recorded run is personalised with your details). Everything stays in this browser until you press <em>Reset demo data</em>.</>
          : <>Pick a sample complaint. You get a private guest workspace with its fictional evidence files; nothing to sign up for. Your data is deleted after {d.session_ttl_hours} hours, or when you press <em>Reset demo data</em>.</>}
      </p>
      {error && <Alert tone="error">{error}</Alert>}
      {busy && slow && !DEMO_FRONTEND && <Alert tone="info" title="Starting your guest session">The free server may be waking up. This can take up to a minute the first time.</Alert>}
      <ul className="grid gap-4 md:grid-cols-2">
        {d.scenarios.map((s) => (
          <li key={s.key}>
            <Card className="h-full">
              <CardHeader><div><CardTitle>{s.title}</CardTitle><CardDescription>{s.company_name} · {titleCase(s.category)}</CardDescription></div></CardHeader>
              <CardContent className="space-y-3">
                <p className="text-sm leading-relaxed text-ink-600">{s.summary}</p>
                <p className="text-xs text-ink-500">Sample evidence: {s.evidence_files.join(", ")}</p>
                <Button onClick={() => start(s)} loading={busy === s.key} disabled={!!busy && busy !== s.key}>
                  Start with this complaint<ArrowRight />
                </Button>
              </CardContent>
            </Card>
          </li>
        ))}
      </ul>
    </div>
  );
}

type StepState = "todo" | "current" | "done";

function GuidedTour() {
  const list = useComplaints({});
  const first = list.data?.items?.[0];
  const id = first?.id ?? "";
  const inv = useInvestigation(id);
  const draft = useDraft(id);
  const status = inv.data?.workflow_status;
  const investigated = !!status && ["awaiting_approval", "completed"].includes(status);
  const approved = status === "completed";
  const running = !!status && ["pending", "running"].includes(status);

  const steps: { title: string; text: string; to: string; cta: string; done: boolean; note?: string }[] = [
    { title: "Read the sample complaint and its evidence", text: "A fictional consumer, company and invoice. Open the evidence to see what the agents will read.",
      to: `/complaints/${id}`, cta: "Open the complaint", done: !!inv.data },
    { title: "Run the eight-agent investigation", text: DEMO_FRONTEND ? "The eight agents run intake, evidence, policy and rights research in parallel, then routing and drafting. In this browser-only demo the progress is revealed on a schedule from output recorded earlier; it is not live." : "A LangGraph workflow runs intake, evidence, policy and rights research in parallel, then routing and drafting. Progress below is read from the server, not animated.",
      to: `/complaints/${id}/investigation`, cta: running ? "Watch it run" : "Start the investigation", done: investigated, note: running ? "Running now" : undefined },
    { title: "Review the findings: consumer rights and routing", text: "Each finding shows its sources and whether it is simulated, AI-generated or needs verification. Rules, not a model, pick the filing channel.",
      to: `/complaints/${id}/investigation`, cta: "Open the findings", done: investigated && !!draft.data },
    { title: "Edit and approve the draft", text: "Nothing is prepared for filing until you approve. Edit any paragraph and see what each statement is based on.",
      to: `/complaints/${id}/builder`, cta: "Open the draft", done: approved },
    { title: "Follow the case in the tracker", text: "After approval the filing agent prepares guided steps and follow-ups. ResolveAI never files for you; you record what you did.",
      to: `/tracker?complaint=${id}`, cta: "Open the tracker", done: approved && !!inv.data },
  ];
  const currentIdx = steps.findIndex((s) => !s.done);
  const state = (i: number): StepState => (steps[i].done ? "done" : i === currentIdx ? "current" : "todo");

  if (list.isPending) return <div className="space-y-3"><Skeleton className="h-16" /><Skeleton className="h-16" /></div>;
  if (!first) return <Alert tone="info" title="No sample complaint yet">Use <em>Reset demo data</em> in the banner above to restore one.</Alert>;

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold">Guided tour <span className="text-sm font-normal text-ink-500">· about 4 minutes</span></h2>
        <p className="mt-1 text-sm text-ink-600">{DEMO_FRONTEND ? "Steps tick off from what you do in this browser: the investigation, the draft and your approval." : "Steps tick off from what actually happened on the server: the investigation, the draft and your approval."}</p>
      </div>
      <ol className="space-y-3">
        {steps.map((s, i) => {
          const st = state(i);
          return (
            <li key={s.title} className={`rounded-card border p-4 ${st === "current" ? "border-accent-300 bg-accent-50/50" : "border-line bg-white"}`}>
              <div className="flex gap-3">
                {st === "done" ? <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-ok-600" aria-label="Done" />
                  : s.note ? <Loader2 className="mt-0.5 size-5 shrink-0 animate-spin text-accent-600" aria-label="In progress" />
                  : <Circle className={`mt-0.5 size-5 shrink-0 ${st === "current" ? "text-accent-600" : "text-ink-300"}`} aria-label={st === "current" ? "Next" : "To do"} />}
                <div className="min-w-0 flex-1 space-y-1">
                  <p className="font-medium text-ink-900">{i + 1}. {s.title}</p>
                  <p className="text-sm leading-relaxed text-ink-600">{s.text}</p>
                </div>
                <Button asChild size="sm" variant={st === "current" ? "primary" : "outline"} className="self-start"><Link to={s.to}>{s.cta}<ArrowRight /></Link></Button>
              </div>
            </li>
          );
        })}
      </ol>
      {approved && <Alert tone="success" title="You have been through the whole flow">Try another sample complaint from <Link className="underline" to="/complaints/new">New complaint</Link>, or reset the demo from the banner.</Alert>}
    </div>
  );
}

function RealVersusSimulated() {
  if (DEMO_FRONTEND) {
    return (
      <Card>
        <CardHeader><div><CardTitle>What this demo is, and is not</CardTitle><CardDescription>This public demo is frontend-only. Honest labelling is part of the product.</CardDescription></div></CardHeader>
        <CardContent className="grid gap-4 text-sm sm:grid-cols-2">
          <div>
            <p className="mb-1 font-medium text-ink-900">Really happening, in your browser</p>
            <ul className="list-disc space-y-1 pl-5 text-ink-600">
              <li>The real ResolveAI interface: the same pages and components as the full app</li>
              <li>The investigation's output: recorded from the real backend running its eight agents on mock providers, then replayed</li>
              <li>Form validation, draft editing with an amount check, approval, tracking and reset, saved in this browser</li>
            </ul>
          </div>
          <div>
            <p className="mb-1 flex items-center gap-1 font-medium text-ink-900"><FlaskConical className="size-4 text-sim-600" aria-hidden />Not running (simulated, and labelled)</p>
            <ul className="list-disc space-y-1 pl-5 text-ink-600">
              <li>No backend, database, LangGraph, language model, web search or OCR. Agent durations are scheduled</li>
              <li>Only the bundled sample evidence has extraction; your own uploads are not read</li>
              <li>Legal pointers are a curated list marked <em>needs verification</em>; this is not legal advice</li>
              <li>Nothing is filed anywhere. No government portal is contacted and no filing confirmation is created</li>
            </ul>
          </div>
        </CardContent>
      </Card>
    );
  }
  return (
    <Card>
      <CardHeader><div><CardTitle>What is real, and what is simulated</CardTitle><CardDescription>Honest labelling is part of the product.</CardDescription></div></CardHeader>
      <CardContent className="grid gap-4 text-sm sm:grid-cols-2">
        <div>
          <p className="mb-1 font-medium text-ink-900">Running for real</p>
          <ul className="list-disc space-y-1 pl-5 text-ink-600">
            <li>FastAPI backend and PostgreSQL database</li>
            <li>The LangGraph graph: eight agents, parallel branches, retries, checkpoints</li>
            <li>Human approval gate that pauses and resumes the workflow</li>
            <li>Authentication, per-user isolation, upload validation, rate limits</li>
          </ul>
        </div>
        <div>
          <p className="mb-1 flex items-center gap-1 font-medium text-ink-900"><FlaskConical className="size-4 text-sim-600" aria-hidden />Simulated (and labelled)</p>
          <ul className="list-disc space-y-1 pl-5 text-ink-600">
            <li>Language-model reasoning: deterministic mock providers, no paid API</li>
            <li>Web research and company policy pages</li>
            <li>Document reading (OCR) and consumer-law pointers: marked <em>needs verification</em></li>
            <li>Government portals: nothing is ever filed; the app only guides you</li>
          </ul>
        </div>
      </CardContent>
    </Card>
  );
}

export function DemoPage() {
  const { user, loading } = useAuth();
  return (
    <div className="min-h-screen bg-surface">
      <header className="border-b border-line bg-white">
        <div className="mx-auto flex h-16 max-w-5xl items-center justify-between px-5">
          <Logo />
          <nav className="flex items-center gap-2" aria-label="Demo">
            {user?.is_demo && <Button asChild variant="outline"><Link to="/dashboard">Open dashboard</Link></Button>}
            <Button asChild variant="ghost"><Link to="/">Home</Link></Button>
          </nav>
        </div>
      </header>
      <DemoBanner hideTour />
      <main className="mx-auto max-w-5xl space-y-6 px-5 py-10">
        <div className="space-y-2">
          <p className="inline-flex items-center gap-2 rounded-full border border-accent-200 bg-white px-3 py-1 text-xs font-medium text-accent-700"><Compass className="size-3.5" aria-hidden />Live demo</p>
          <h1 className="text-3xl font-semibold">{user?.is_demo ? "Your demo workspace" : "Explore ResolveAI"}</h1>
        </div>
        <WakeNotice />
        {loading ? <Spinner label="Loading" /> : user?.is_demo ? <GuidedTour /> : <ScenarioPicker />}
        <RealVersusSimulated />
        <p className="text-xs text-ink-500">Fictional people and companies only. Not legal advice. Do not enter real personal information.</p>
      </main>
    </div>
  );
}
