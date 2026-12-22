import {
  ArrowRight, BadgeCheck, Bot, ClipboardCheck, FileSearch, FileText, FolderLock, Gavel, Route, ScanSearch, ShieldCheck,
  UserCheck, Waypoints, FlaskConical, ShieldQuestion, Compass,
} from "lucide-react";
import { Link } from "react-router-dom";
import { useDemoInfo } from "@/api/demo";
import { useAuth } from "@/auth/AuthContext";
import { Logo } from "@/components/layout/Logo";
import { Button } from "@/components/ui/button";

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
  { n: "2", title: "Watch the investigation", text: "See each agent's real progress, sources and findings as they are produced." },
  { n: "3", title: "Review and approve", text: "Edit the draft, see what each statement is based on, and approve it yourself." },
  { n: "4", title: "File and follow up", text: "Use the prepared guidance to file on the right channel, then track the outcome." },
];

export function LandingPage() {
  const { user } = useAuth();
  const demo = useDemoInfo();
  const demoOn = demo.data?.enabled === true;
  return (
    <div className="min-h-screen bg-white">
      <header className="border-b border-line">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-5">
          <Logo />
          <nav className="flex items-center gap-2" aria-label="Account">
            {user ? (
              <Button asChild><Link to="/dashboard">Open dashboard</Link></Button>
            ) : (
              <>
                {demoOn ? (
                  <Button asChild><Link to="/demo"><Compass />Explore Live Demo</Link></Button>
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
            <div className="flex flex-wrap gap-3">
              {demoOn && !user ? (
                <Button asChild size="lg"><Link to="/demo"><Compass />Explore Live Demo<ArrowRight /></Link></Button>
              ) : (
                <Button asChild size="lg"><Link to={user ? "/complaints/new" : "/register"}>Start a complaint <ArrowRight /></Link></Button>
              )}
              <Button asChild size="lg" variant="outline"><a href="#how-it-works">How it works</a></Button>
            </div>
            {demoOn && !user && <p className="text-sm text-ink-600">No sign-up: you get a private guest workspace with a sample complaint. Takes about 4 minutes.</p>}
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

      <section className="bg-ink-950">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-5 py-12">
          <h2 className="max-w-lg text-2xl font-semibold text-white">Ready to put your complaint in order?</h2>
          <Button asChild size="lg"><Link to={user ? "/complaints/new" : demoOn ? "/demo" : "/register"}>{demoOn && !user ? "Explore Live Demo" : "Start a complaint"} <ArrowRight /></Link></Button>
        </div>
      </section>
      <footer className="border-t border-line px-5 py-6 text-center text-xs text-ink-500">
        ResolveAI provides general information to help you prepare complaints. It is not legal advice and is not affiliated with any
        government body.
      </footer>
    </div>
  );
}
