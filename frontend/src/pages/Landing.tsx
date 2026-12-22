import {
  ArrowRight, BadgeCheck, Bot, ClipboardCheck, FileSearch, FileText, FolderLock, Gavel, Route, ScanSearch, ShieldCheck,
  UserCheck, Waypoints, FlaskConical, ShieldQuestion, Compass, Layers, Telescope,
} from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError } from "@/api/client";
import { useDemoInfo } from "@/api/demo";
import { useAuth } from "@/auth/AuthContext";
import { Logo } from "@/components/layout/Logo";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/feedback";
import { DEMO_FRONTEND } from "@/demo/flag";

const AGENTS = [
  { icon: ClipboardCheck, name: "Intake", text: "Structures your account into a clear profile and asks only for what is missing." },
  { icon: ScanSearch, name: "Evidence", text: "Reads invoices and messages, extracts dates and amounts, and flags inconsistencies." },
  { icon: FileSearch, name: "Policy research", text: "Finds the company's own refund, return and warranty terms and keeps the source." },
  { icon: Gavel, name: "Consumer rights", text: "Points to provisions that may be relevant, each marked as needing verification." },
  { icon: Waypoints, name: "Routing", text: "Rules, not a model, decide whether to start with the company, the NCH or e-Jagriti." },
  { icon: FileText, name: "Drafting", text: "Writes the complaint using only facts that trace to your records, and checks it." },
  { icon: Route, name: "Filing and tracking", text: "Prepares step-by-step guidance and tracks follow-ups after you file." },
  { icon: ShieldCheck, name: "Supervisor", text: "Coordinates the others, retries failures and pauses for your approval." },
];

const STEPS = [
  { n: "1", title: "Describe what happened", text: "Answer a short guided form and upload invoices, screenshots and emails." },
  { n: "2", title: "Watch the investigation", text: DEMO_FRONTEND ? "Follow each agent's status, findings and sources as the run unfolds (a recorded run, replayed)." : "See each agent's real progress, sources and findings as they are produced." },
  { n: "3", title: "Review and approve", text: "Edit the draft, see what each statement is based on, and approve it yourself." },
  { n: "4", title: "File and follow up", text: "Use the prepared guidance to file on the right channel, then track the outcome." },
];

const STACK: { group: string; items: string[] }[] = [
  { group: "This demo (runs in your browser)", items: ["React 19", "TypeScript", "Vite", "Tailwind CSS v4", "TanStack Query", "react-hook-form + zod", "localStorage", "Recorded agent output (JSON)"] },
  { group: "The full application", items: ["FastAPI", "LangGraph (eight agents)", "PostgreSQL + Alembic", "Qdrant (RAG)", "Pluggable LLM, search and OCR providers", "Docker Compose"] },
];

/** The two ways into the frontend-only demo: pick a scenario, or open a finished investigation straight away. */
function DemoEntry({ size = "lg" }: { size?: "lg" | "md" }) {
  const { startDemo } = useAuth();
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function sample() {
    setError(null); setBusy(true);
    try {
      const id = await startDemo(undefined, { prerun: true });
      nav(`/complaints/${id}/investigation`);
    } catch (e) {
      setBusy(false);
      setError(e instanceof ApiError ? e.message : "Could not open the sample investigation.");
    }
  }
  return (
    <>
      <div className="flex flex-wrap gap-3">
        <Button asChild size={size}><Link to="/demo"><Compass />Start Interactive Demo<ArrowRight /></Link></Button>
        <Button size={size} variant="outline" onClick={sample} loading={busy}><Telescope />Explore Sample Investigation</Button>
      </div>
      {error && <Alert tone="error" className="mt-3">{error}</Alert>}
    </>
  );
}

export function LandingPage() {
  const { user } = useAuth();
  const demo = useDemoInfo();
  const demoOn = DEMO_FRONTEND || demo.data?.enabled === true;
  return (
    <div className="min-h-screen bg-white">
      <header className="border-b border-line">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-5">
          <div className="flex items-center gap-3">
            <Logo />
            {DEMO_FRONTEND && <span className="rounded-full border border-[#d4cbef] bg-sim-50 px-2.5 py-0.5 text-[11px] font-semibold tracking-wide text-[#3d2a80]">DEMO MODE</span>}
          </div>
          <nav className="flex items-center gap-2" aria-label="Account">
            {user ? (
              <Button asChild><Link to="/dashboard">Open dashboard</Link></Button>
            ) : (
              <>
                {demoOn ? (
                  <Button asChild><Link to="/demo"><Compass />{DEMO_FRONTEND ? "Start Interactive Demo" : "Explore Live Demo"}</Link></Button>
                ) : (
                  <>
                    <Button asChild variant="ghost"><Link to="/login">Sign in</Link></Button>
                    <Button asChild><Link to="/register">Get started</Link></Button>
                  </>
                )}
              </>
            )}
          </nav>
        </div>
      </header>

      <section className="border-b border-line bg-gradient-to-b from-accent-50/60 to-white">
        <div className="mx-auto grid max-w-6xl gap-10 px-5 py-16 lg:grid-cols-[1.1fr_0.9fr] lg:py-24">
          <div className="space-y-6">
            <p className="inline-flex items-center gap-2 rounded-full border border-accent-200 bg-white px-3 py-1 text-xs font-medium text-accent-700">
              <UserCheck className="size-3.5" aria-hidden /> Built for consumers in India
            </p>
            <h1 className="text-4xl font-semibold leading-[1.1] sm:text-5xl">
              Investigate, document and track a consumer complaint, from first email to resolution.
            </h1>
            <p className="max-w-xl text-lg leading-relaxed text-ink-600">
              Eight cooperating agents gather your evidence, research the company's own policies, and draft a complaint that
              only states what your records support. You stay in control of every submission.
            </p>
            {DEMO_FRONTEND ? (
              <>
                <DemoEntry />
                <p className="text-sm text-ink-600">No sign-up, no backend: everything runs in your browser. Takes about 4 minutes. <a className="underline" href="#how-it-works">How it works</a></p>
              </>
            ) : (
              <div className="flex flex-wrap gap-3">
                {demoOn && !user ? (
                  <Button asChild size="lg"><Link to="/demo"><Compass />Explore Live Demo<ArrowRight /></Link></Button>
                ) : (
                  <Button asChild size="lg"><Link to={user ? "/complaints/new" : "/register"}>Start a complaint <ArrowRight /></Link></Button>
                )}
                <Button asChild size="lg" variant="outline"><a href="#how-it-works">How it works</a></Button>
              </div>
            )}
            {!DEMO_FRONTEND && demoOn && !user && <p className="text-sm text-ink-600">No sign-up: you get a private guest workspace with a sample complaint. Takes about 4 minutes.</p>}
            <p className="text-sm text-ink-500">Not a law firm and not legal advice. ResolveAI helps you prepare; it does not file for you.</p>
          </div>

          <div className="self-start rounded-card border border-line bg-white p-5 shadow-pop" aria-label="How information is labelled">
            <p className="mb-4 text-sm font-semibold text-ink-950">Every statement says where it came from</p>
            <ul className="space-y-3 text-sm">
              {[
                { i: BadgeCheck, c: "text-ok-600 bg-ok-50", t: "Verified", d: "Checked against an authoritative source." },
                { i: Bot, c: "text-accent-700 bg-accent-50", t: "AI-generated", d: "Written by a model from your inputs. Review it." },
                { i: ShieldQuestion, c: "text-warn-600 bg-warn-50", t: "Needs verification", d: "A pointer to confirm against the official text." },
                { i: FlaskConical, c: "text-sim-600 bg-sim-50", t: "Simulated", d: "Demo data from mock providers, clearly marked." },
              ].map(({ i: Icon, c, t, d }) => (
                <li key={t} className="flex gap-3">
                  <span className={`grid size-8 shrink-0 place-items-center rounded-md ${c}`}><Icon className="size-4" aria-hidden /></span>
                  <span><span className="font-medium text-ink-900">{t}.</span> <span className="text-ink-600">{d}</span></span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      <section id="how-it-works" className="mx-auto max-w-6xl scroll-mt-4 px-5 py-16">
        <h2 className="text-2xl font-semibold">How it works</h2>
        <ol className="mt-8 grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
          {STEPS.map((s) => (
            <li key={s.n} className="space-y-2">
              <span className="grid size-8 place-items-center rounded-full bg-ink-900 text-sm font-semibold text-white" aria-hidden>{s.n}</span>
              <h3 className="font-semibold">{s.title}</h3>
              <p className="text-sm leading-relaxed text-ink-600">{s.text}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="border-y border-line bg-surface" aria-labelledby="agents-h">
        <div className="mx-auto max-w-6xl px-5 py-16">
          <h2 id="agents-h" className="text-2xl font-semibold">An agentic workflow you can inspect</h2>
          <p className="mt-2 max-w-2xl text-sm text-ink-600">
            A supervisor coordinates specialised agents on a LangGraph workflow with checkpoints, retries and a mandatory human
            approval step. Each agent's output is validated and stored, so you can see exactly what was found and from where.
          </p>
          <ul className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {AGENTS.map(({ icon: Icon, name, text }) => (
              <li key={name} className="rounded-card border border-line bg-white p-4 shadow-card">
                <Icon className="size-5 text-accent-600" aria-hidden />
                <h3 className="mt-3 text-sm font-semibold">{name}</h3>
                <p className="mt-1 text-sm leading-relaxed text-ink-600">{text}</p>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section className="mx-auto grid max-w-6xl gap-8 px-5 py-16 md:grid-cols-3">
        {[
          { icon: ShieldCheck, t: "No invented law", d: "Legal pointers come from a curated list and are always marked as needing verification. If something is not in it, it is not cited." },
          { icon: UserCheck, t: "You approve everything", d: "Nothing is submitted without your explicit approval, and ResolveAI never bypasses a portal's login or CAPTCHA." },
          { icon: FolderLock, t: "Private by default", d: "Your complaints and files are visible only to you, and secrets are never exposed to the browser." },
        ].map(({ icon: Icon, t, d }) => (
          <div key={t} className="space-y-2">
            <Icon className="size-5 text-accent-600" aria-hidden />
            <h3 className="font-semibold">{t}</h3>
            <p className="text-sm leading-relaxed text-ink-600">{d}</p>
          </div>
        ))}
      </section>

      {DEMO_FRONTEND && (
        <>
          <section className="border-y border-line bg-surface" aria-labelledby="stack-h">
            <div className="mx-auto max-w-6xl px-5 py-16">
              <h2 id="stack-h" className="flex items-center gap-2 text-2xl font-semibold"><Layers className="size-5 text-accent-600" aria-hidden />Technology</h2>
              <div className="mt-6 grid gap-6 md:grid-cols-2">
                {STACK.map((g) => (
                  <div key={g.group} className="rounded-card border border-line bg-white p-5 shadow-card">
                    <h3 className="text-sm font-semibold">{g.group}</h3>
                    <ul className="mt-3 flex flex-wrap gap-2">
                      {g.items.map((i) => <li key={i} className="rounded-full border border-line bg-surface px-3 py-1 text-xs text-ink-700">{i}</li>)}
                    </ul>
                  </div>
                ))}
              </div>
            </div>
          </section>
          <section className="mx-auto max-w-6xl px-5 py-16" aria-labelledby="demo-vs-full-h">
            <h2 id="demo-vs-full-h" className="text-2xl font-semibold">This public demo and the full application</h2>
            <div className="mt-6 grid gap-6 md:grid-cols-2">
              <div className="rounded-card border border-line p-5">
                <h3 className="font-semibold">Interactive frontend demo (this site)</h3>
                <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-ink-600">
                  <li>The real interface, running with no backend, database or API keys</li>
                  <li>Five fictional scenarios; the agents' output was recorded from the real backend on mock providers and is replayed on a schedule</li>
                  <li>Agent durations are simulated. LangGraph does not run in the browser</li>
                  <li>Your uploads are not read; only the bundled sample evidence has extraction</li>
                  <li>Nothing is filed anywhere and no filing confirmation is ever created</li>
                </ul>
              </div>
              <div className="rounded-card border border-line p-5">
                <h3 className="font-semibold">Full application (open source)</h3>
                <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-ink-600">
                  <li>A FastAPI backend runs the eight-agent LangGraph workflow with checkpoints, retries and parallel branches</li>
                  <li>Real language-model, web-research, RAG and OCR providers, switched on with your own keys</li>
                  <li>Accounts, per-user isolation, audit log, rate limits and a database</li>
                  <li>Still guidance only: it prepares, you submit on the official portal</li>
                </ul>
              </div>
            </div>
          </section>
        </>
      )}

      <section className="bg-ink-950">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-5 py-12">
          <h2 className="max-w-lg text-2xl font-semibold text-white">Ready to put your complaint in order?</h2>
          <Button asChild size="lg"><Link to={user ? "/complaints/new" : demoOn ? "/demo" : "/register"}>{demoOn && !user ? (DEMO_FRONTEND ? "Start Interactive Demo" : "Explore Live Demo") : "Start a complaint"} <ArrowRight /></Link></Button>
        </div>
      </section>
      <footer className="border-t border-line px-5 py-6 text-center text-xs text-ink-500">
        ResolveAI provides general information to help you prepare complaints. It is not legal advice and is not affiliated with any
        government body.
      </footer>
    </div>
  );
}
