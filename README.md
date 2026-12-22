# ResolveAI

**Autonomous consumer complaint investigation, resolution and tracking for Indian consumers.**

ResolveAI turns a consumer problem into a documented grievance:

> Problem → Evidence → Investigation → Policy research → Consumer-rights analysis →
> Complaint draft → **your approval** → Filing guidance (company / NCH / e-Jagriti) → Tracking → Escalation

A LangGraph workflow of eight agents does the investigation. Deterministic rules, not the language model, decide which
channel to use. Every AI-produced finding is labelled (*verified source*, *AI generated*, *needs verification*,
*simulated*), and nothing is filed without your explicit approval. ResolveAI is not a law firm and does not give legal advice.

## Live demo

> **LIVE DEMO: `<add your Vercel URL here after you deploy; see docs/VERCEL_FRONTEND_DEMO.md>`**
>
> No URL is listed because this repository has not been deployed by its author. The demo is a **static frontend only**: import the
> repo into Vercel, set Root Directory `frontend` and the variable `VITE_DEMO_MODE=true`, press Deploy. No backend, database or API key.
> Step by step: [docs/VERCEL_FRONTEND_DEMO.md](docs/VERCEL_FRONTEND_DEMO.md).

**Two ways to run ResolveAI, and how they differ**

| | **Interactive frontend demo** (the live demo above) | **Full backend-enabled app** |
|---|---|---|
| Hosting | Vercel Hobby, static files only | FastAPI + PostgreSQL (+ Redis, Qdrant) via Docker Compose, or the optional free Render + Neon path |
| Agents | Output **recorded from the real backend's mock-mode workflow** and replayed on a schedule in the browser. LangGraph does **not** run in the browser | The real eight-agent LangGraph workflow, with checkpoints, parallel branches, retries and a pause for approval |
| AI, search, OCR | None. Mock-provider output only, labelled *simulated* | Pluggable real providers (Claude / Qwen, Tavily, Google, Vision, Qdrant, Resend) behind interfaces, switched on with your keys |
| Evidence | Bundled sample evidence has extraction computed ahead of time; **your uploads are not read** | Real parsing and OCR, deterministic extractors, consistency checks |
| Accounts and data | Guest only; progress in this browser's `localStorage` | Registration, MFA, per-user isolation, audit log, database |
| Filing | Guidance only. Nothing is filed and **no confirmation is ever created** | Guidance only, too: ResolveAI never submits to a government portal |
| Enabled by | `VITE_DEMO_MODE=true` at build time | The default build (`VITE_API_BASE_URL` points at the API) |

**How a visitor uses the frontend demo (3 to 5 minutes, no sign-up):**

1. Open the site; the **DEMO MODE** badge is visible throughout. Press **Start Interactive Demo** (pick one of five fictional scenarios, or enter your own complaint in the six-step wizard) or **Explore Sample Investigation** (opens a finished run).
2. In the wizard, fill from a sample or type your own; use **Use sample evidence** to attach the bundled documents (the app says plainly that no OCR happens).
3. Watch the **eight agents** on the workflow graph: status, simulated durations, dependencies; open any agent for its purpose, findings and structured result.
4. Read the evidence findings, policy findings, consumer-rights analysis (sources *simulated*, legal pointers *need verification*) and the routing recommendation.
5. Edit the draft, regenerate it as another type, copy it, and **approve** it. Edits are saved in the session; an amount the records cannot support blocks approval.
6. Open the **tracker**: filing preparation, follow-up schedule, timeline. **Reset demo data** starts over.

Honest limits are stated in the app itself (banner, investigation page, evidence step, tracker). Not legal advice; fictional companies only.

## Screenshots

Taken from the running app (local stack: PostgreSQL 16, the Render start script, a production frontend build).

| | |
|---|---|
| ![Landing page with Explore Live Demo](docs/screenshots/01-landing.png) | ![Choose a sample complaint](docs/screenshots/02-choose-sample.png) |
| Landing page | Guest starts; choose a sample |
| ![Guided tour](docs/screenshots/04-guided-tour.png) | ![Eight agents and live activity](docs/screenshots/05-investigation.png) |
| Guided tour (ticks from real server state) | Investigation: eight agents, durations, live event log |
| ![Consumer rights analysis](docs/screenshots/06-consumer-rights.png) | ![Routing recommendation](docs/screenshots/07-routing.png) |
| Consumer-rights analysis (pending verification) | Routing recommendation |
| ![Editable draft](docs/screenshots/08-draft.png) | ![Approved, how to file](docs/screenshots/09-approved-filing-guidance.png) |
| Editable draft with deterministic checks | Approved; manual filing guidance |
| ![Resolution tracker](docs/screenshots/10-tracker.png) | ![Dashboard](docs/screenshots/11-dashboard.png) |
| Resolution tracker | Dashboard |
| ![Mobile landing](docs/screenshots/12-mobile-landing.png) | ![Mobile workspace](docs/screenshots/13-mobile-workspace.png) |
| Mobile: landing | Mobile: workspace |

**Frontend-only demo (Vercel, no backend):**

| | |
|---|---|
| ![Frontend demo landing](docs/screenshots/14-frontend-demo-landing.png) | ![Agent workflow graph](docs/screenshots/15-frontend-demo-agent-graph.png) |
| Landing with DEMO MODE badge and both entry points | Eight-agent workflow graph with the approval gate and the simulation disclosure |
| ![Agent detail](docs/screenshots/16-frontend-demo-agent-detail.png) | ![Tracker](docs/screenshots/17-frontend-demo-tracker.png) |
| One agent: purpose, dependencies, findings, structured result | Tracker: filing preparation only, no portal submission |

## Architecture

```mermaid
flowchart LR
  U[Visitor's browser]
  subgraph Vercel["Vercel Hobby (free)"]
    FE["React + TypeScript + Vite SPA<br/>vercel.json: SPA rewrite, CSP"]
  end
  subgraph Render["Render Free web service (512 MB, one process)"]
    API["FastAPI<br/>auth, demo sessions, limits, rate limiting"]
    WF["LangGraph workflow<br/>8 agents, supervisor, approval interrupt"]
    API --> WF
  end
  subgraph Neon["Neon Free PostgreSQL"]
    DB[("users, complaints, evidence files,<br/>events, drafts, tracker, checkpoints")]
  end
  U -->|HTTPS| FE
  FE -->|"HTTPS + JWT (VITE_API_BASE_URL, CORS allow-list)"| API
  API --> DB
  WF -->|"state + checkpoints"| DB
  WF -.->|"MOCK_MODE: simulated providers"| M["Mock LLM / search / OCR / RAG<br/>labelled SIMULATED"]
  WF -.->|"real mode only (not in the demo)"| R["Claude / Qwen, Tavily, Vision, Qdrant, Resend"]
```

**Full production** uses the same code with Docker Compose, Redis + Celery workers, Qdrant, ClamAV and S3 (see [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md)). Nothing was removed to make the free demo; the demo only chooses the in-process options (`TASK_RUNNER=background`, `RATE_LIMIT_BACKEND=memory`, `STORAGE_BACKEND=database`, `CHECKPOINT_BACKEND=postgres`).

## The eight-agent architecture

```mermaid
flowchart TD
  S{Supervisor<br/>route() and validate() are pure functions}
  S --> A1[1 Intake]
  S --> A2[2 Evidence intelligence]
  S --> A3[3 Policy research]
  S --> A4[4 Consumer rights]
  A1 --> S
  A2 --> S
  A3 --> S
  A4 --> S
  S --> A5[5 Eligibility and routing]
  S --> A6[6 Complaint drafting]
  A5 --> S
  A6 --> S
  S -->|missing information| P1([pause: ask the user])
  S -->|draft validated| P2([pause: user approval])
  P2 -->|approved| A7[7 Filing and tracking]
  A7 --> S
  S --> E([finalize])
```

| # | Agent | What it does | Decides with |
|---|---|---|---|
| 1 | Intake | Structures the complaint, lists blocking and recommended missing information | rules; the model only helps phrase |
| 2 | Evidence intelligence | Extracts amounts, dates, references; checks consistency; flags missing evidence | deterministic extractors |
| 3 | Policy research | Finds the company's own refund and warranty policy, with source and timestamp | search provider (simulated in the demo) |
| 4 | Consumer rights | Points to provisions that *may* apply | curated knowledge base only; never invented |
| 5 | Eligibility and routing | Recommends company, NCH or e-Jagriti; indicative limitation date | pure functions |
| 6 | Complaint drafting | Drafts and validates the letter from traceable facts | templates, model narrative, deterministic validator |
| 7 | Filing and tracking | Builds the filing guidance, checklist and follow-up plan; **never submits** | guidance providers |
| 8 | Supervisor | Routes, retries, requests information, validates, pauses for approval | `route()` and `validate()` |

Evidence, policy and rights run **in parallel**; a non-critical agent that fails degrades the result instead of failing the run; a critical one retries and then fails visibly. The interface shows each agent as *running*, *completed*, *failed* or *skipped / waiting*, with its duration, a one-line reasoning summary (the structured result, not hidden model reasoning), and its sources. See [docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md).

## Evidence intelligence

Documents (text, PDF, images) are parsed, and OCR runs when a document is an image. **Deterministic extractors** (not a language model) pull
amounts, dates, order and transaction references, and refund status, then a consistency check compares them with what the consumer wrote:
a bank credit that differs from the claimed refund, or an order number that appears differently in two documents, becomes a flagged
*inconsistency* with the evidence it came from. Each document gets a category and a confidence, and missing evidence (for example no proof of
the earlier contact) is listed. The drafting agent may state only what traces to these records. In the frontend demo this stage is shown from output precomputed by the same
extractors on the bundled sample documents and is labelled that way.

## Human-in-the-loop approval

The workflow **pauses** at two points: when blocking information is missing (it asks you), and when a draft has passed validation (it waits for you).
Nothing is prepared for filing until you press **Approve**, which asks for a second confirmation. A draft whose amounts or dates cannot be traced to
your records fails validation and cannot be approved. Approval resumes the checkpointed workflow, which only then runs the Filing agent, and even then
the result is guidance for you to act on. ResolveAI never logs into a portal, never solves a CAPTCHA and does not assume a public NCH or e-Jagriti API.

## Research and RAG architecture

Policy research and consumer-rights analysis are separate on purpose. **Policy research** searches for the company's own terms through a search
provider, fetches only an allow-listed set of official sources, and stores each finding with its source, retrieval time and a verification label.
**Consumer-rights analysis** retrieves from a curated, versioned knowledge base: documents are parsed and chunked with page and section tracking,
embedded, stored in Qdrant, retrieved with metadata filters and re-ranked. The agent may cite only what retrieval returned, and every pointer is
marked *needs verification*; if the knowledge base has nothing, nothing is cited (no invented sections). In mock mode (and so in the demos) embeddings are
deterministic and the knowledge base is a small labelled demo table. Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md).

## The full application's LangGraph workflow

The real backend compiles the graph shown above with LangGraph: a supervisor node whose `route()` and `validate()` are pure functions of the stored
state, three research agents that run **in parallel** and write to separate state keys, conditional edges, retry with backoff for each agent, a
PostgreSQL **checkpointer** so a paused or crashed run resumes where it stopped, cancellation, and an interrupt for approval. The frontend demo does
not run this graph; it replays what the graph produced.

## Features

* **Frontend-only demo:** the whole journey in the browser with no backend (`VITE_DEMO_MODE=true`), five scenarios, workflow graph and per-agent details, honest labelling of everything simulated.
* **Backend guest demo (optional):** one-click, no registration, per-guest isolation, sample data, guided tour, reset, automatic expiry.
* Register, log in, protected routes, optional TOTP MFA, refresh-token rotation, account deletion (regular accounts).
* Six-step new-complaint wizard with evidence upload (text, PDF, images) and strict validation (extension, content signature, size).
* Evidence vault: extraction of amounts, dates and references, consistency checks, missing-evidence hints, download, reprocess, delete.
* Investigation workspace: the live feed is the server's persisted event log (no front-end timers); pauses for missing information and for your approval; cancel and resume.
* Complaint builder: five draft types, validation against your own facts, editing with version history, regeneration, export.
* Filing preparation: checklist, portal link, copy-ready fields, follow-up plan. **Government filing is manual and guided**; ResolveAI does not submit and does not assume an NCH or e-Jagriti API.
* Resolution tracker: status changes, follow-ups, reminders, company responses, escalation; dashboard from the database.
* Real-provider adapters (Claude, Qwen, Tavily, Google Search/Vision, Qdrant, Resend, S3) on official SDKs, behind interfaces, off in the demo.

## Stack

React 19 · TypeScript · Vite · Tailwind · Radix-based UI components · TanStack Query · React Hook Form · Zod · Recharts · Lucide  
FastAPI · SQLAlchemy · Alembic · PostgreSQL / SQLite · JWT · PyMuPDF · **LangGraph** (PostgreSQL checkpointer) · Celery / Redis · Qdrant  
Docker · GitHub Actions · Pytest · Vitest · Playwright · Vercel (frontend demo) · Render + Neon (optional backend demo)

## What is simulated, and what is not verified

Please read this before trusting any output.

| Area | State |
|---|---|
| Web research, OCR, embeddings, LLM in mock mode | **Simulated.** Deterministic mock output, always labelled `[SIMULATED]` in the UI and API. Not real research. |
| Legal references | **Mock mode:** a small hand-written table, every item marked **needs verification** (it was written from model memory and has not been checked against the official text). **Real mode:** only passages from documents an operator has ingested from official sources; the knowledge base starts **empty**, and with nothing ingested the Rights agent suggests no provisions and says so. Either way, check any citation against the official text or with a legal professional before relying on it. |
| Limitation periods, jurisdiction limits, 7-day and 30-day wait rules | Indicative figures and product heuristics, flagged as such. They are not legal deadlines. |
| NCH and e-Jagriti | **Not integrated.** There is no assumed public API. The app prepares guidance and you file on the portal yourself, completing login, OTP and CAPTCHA. Mock mode can produce a *simulated* reference number for demonstration. |
| Real provider adapters (Claude, Qwen, Tavily, Google Search, Google Vision OCR, embeddings, Qdrant, SMTP, Resend, S3, ClamAV) | Built on the vendors' **official SDKs** and tested with fake transports under those SDKs (requests, retries, errors, usage, truncation, validation). **Never run against the live services.** An opt-in suite for that exists (`backend/tests_live`) and has never been run. Expect to adjust the adapters on first contact. |
| Email | Verification, password reset and notification emails are implemented (SMTP or Resend, async, rate limited, logged). **Tested against fakes and mocked transports only; no real message has been sent.** Mock mode sends nothing. Reminders need Celery beat or cron. |
| Docker images, nginx image, production compose overlay, GitHub Actions workflows | Written but **not run**: no image was built (registry unreachable from the sandbox) and no workflow ran on a real runner. The workflows pass `actionlint` and their commands were run locally. |
| Two API endpoints (`GET .../submissions`, `GET .../follow-ups`) | Implemented and tested but not used by the UI, which reads the same data from the tracker endpoint. |

When `MOCK_MODE=false`, a provider with a missing credential fails with HTTP 503 `provider_not_configured`. There is no
silent fallback to fake data.

## Run it locally (no Docker, no keys)

Requirements: Python 3.13 (the version it was developed and tested on), Node 22.

```bash
cp .env.example .env

# 1. Backend  → http://localhost:8000/docs
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
export DATABASE_URL=sqlite:///./dev.db
alembic upgrade head
uvicorn app.main:app --reload

# 2. Frontend (new terminal)  → http://localhost:5173
cd frontend
npm install
npm run dev

# 3. Optional: load the five example complaints (new terminal, API running)
cd backend && python scripts/seed_demo.py --email demo@example.com    # prints the demo password once
```

**Run it in demo mode locally** (what the free deployment runs; guests only, registration closed):

```bash
cd backend
export DEMO_MODE=true MOCK_MODE=true DATABASE_URL=sqlite:///./demo.db
alembic upgrade head && uvicorn app.main:app --port 8000          # then, in frontend/: npm run dev, open /demo
python scripts/demo_smoke.py --api-url http://localhost:8000      # 38 HTTP checks of the whole guest journey
```

With Docker: `cp .env.example .env && docker compose up --build` (App `:5173`, API `:8000`). The compose setup is unverified; see the development guide.

## Deploy the live demo

**Frontend-only on Vercel (recommended, free, no backend):** Root Directory `frontend`, Framework Vite, Build Command `npm run build`,
Output `dist`, environment variable `VITE_DEMO_MODE=true`. Nothing else is required (`VITE_API_BASE_URL` is not needed). Full steps,
the exact settings table and troubleshooting: **[docs/VERCEL_FRONTEND_DEMO.md](docs/VERCEL_FRONTEND_DEMO.md)**.

**Optional, with the real backend:** Vercel (frontend) + Render (backend) + Neon (PostgreSQL), all free plans, no key needed. Files:
[`render.yaml`](render.yaml), [`.env.demo.example`](.env.demo.example). Follow [docs/FREE_DEMO_DEPLOYMENT.md](docs/FREE_DEMO_DEPLOYMENT.md). Note that the
Content-Security-Policy in `frontend/vercel.json` allows only `'self'` for connections (the frontend demo needs nothing else), so for
this option add your Render origin to `connect-src`. The first visit after 15 idle minutes waits up to about a minute while Render wakes.

## Example scenarios

`seed_demo.py` (or the same data in `backend/app/demo/scenarios.py`) creates, with matching evidence, and investigates:

| Scenario | Expected result |
|---|---|
| Defective product, refund rejected | Escalate to NCH |
| Delayed delivery | Contact company support first |
| Warranty claim rejected | Escalate to NCH |
| Incorrect subscription billing | Contact company support first |
| Hotel cancellation refund dispute | Escalate to NCH |

`backend/tests/test_scenarios.py` asserts these outcomes through the whole workflow.

## Tests

```bash
cd backend  && pytest -q tests                 # 594 tests, SQLite, mock providers, no network
cd backend  && python scripts/check_deploy_config.py     # render.yaml / vercel.json / start.sh accepted by the app's own guards
cd frontend && npm test                        # 131 Vitest tests (includes an axe accessibility check of 9 screens)
cd frontend && npm run build && npm run check:bundle   # production build has no loopback URL and no secret-looking value
cd frontend && npm run e2e                     # Playwright journey against a live mock-mode backend
E2E_DEMO=1 npx playwright test e2e/demo.spec.ts   # the recruiter journey in a real browser (needs the demo-mode API, see the guide)
```

The backend suite also passes against PostgreSQL 16 including the LangGraph Postgres checkpointer
(`TEST_DATABASE_URL`, `TEST_CHECKPOINT_BACKEND=postgres`). The demo journey was additionally run against PostgreSQL 16 through the exact Render start script
(migrations 0001 to 0007, guest journey, restart with a workflow waiting for approval, expiry cleanup). The opt-in suite that calls real providers (`backend/tests_live`) has never been run.
What the tests prove and do not prove: [docs/TESTING_GUIDE.md](docs/TESTING_GUIDE.md). CI for the demo: `.github/workflows/demo.yml` (not yet run on GitHub).

## Security and limitations

* **Demo isolation:** every guest is a separate user with a random unusable password; all queries are owner-scoped; there is no admin and no shared account; registration is closed; guest data expires and is purged with its files and checkpoints.
* **Abuse limits:** per-address and global hourly sign-up ceilings, an active-guest cap, per-guest caps on complaints, evidence, investigations and upload size, reset rate limit, request rate limiting.
* **Uploads:** extension allow-list, content-signature check, size limits; files are stored in PostgreSQL (the free host's disk is wiped on restart) and are served as attachments, never rendered.
* **Secrets:** never in git, never in the bundle (CI scans it), never in logs (PII redaction on). Production refuses weak JWT secrets and an open-registration demo.
* **Limitations of the free demo:** simulated AI, search and sources (labelled); cold starts; guest access tokens live in `localStorage` (fine for sample data, not for real data); per-IP limits depend on Render's proxy headers (the global ceiling does not); Vercel Hobby is for non-commercial use.
* **Never claimed:** a government submission, a verified legal citation, regulatory compliance, a live-provider test, or a deployment. See [docs/SECURITY.md](docs/SECURITY.md) and [docs/PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md).

## Documentation

| Document | Contents |
|---|---|
| [docs/VERCEL_FRONTEND_DEMO.md](docs/VERCEL_FRONTEND_DEMO.md) | **The frontend-only live demo (Vercel, no backend):** exact settings, how it works, what is simulated, the five scenarios, refreshing fixtures |
| [docs/FREE_DEMO_DEPLOYMENT.md](docs/FREE_DEMO_DEPLOYMENT.md) | **Optional backend demo (Vercel + Render + Neon):** the 14 dashboard steps, troubleshooting, free-tier limits, what only you can do |
| [docs/PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md) | **Start here before deploying:** implemented and tested / not live-tested / needs credentials / needs outside authorisation / not implemented |
| [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) | Logs, ids, metrics, operations page, optional tracing, what is not covered |
| [docs/SECURITY.md](docs/SECURITY.md) | Implemented controls, unverified items, known gaps, deployment checklist |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, design decisions, frontend layout, security and known limits |
| [docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md) | The graph, each agent, routing rules, checkpoints, retries, anti-hallucination controls |
| [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) | Conventions, error codes and the generated endpoint table |
| [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | Relationships and the generated table reference |
| [docs/INTEGRATION_GUIDE.md](docs/INTEGRATION_GUIDE.md) | Provider interfaces, configuration, what is verified, adding a provider |
| [docs/ENVIRONMENT_VARIABLES.md](docs/ENVIRONMENT_VARIABLES.md) | Every setting with type, default and meaning (generated from the code), and what to supply per provider |
| [docs/TESTING_GUIDE.md](docs/TESTING_GUIDE.md) | Every test suite, how to run it, what it proves and what it does not |
| [docs/USER_ACTION_CHECKLIST.md](docs/USER_ACTION_CHECKLIST.md) | **Only what needs you:** credentials, accounts, approvals, real-world verification |
| [docs/PROJECT_PROGRESS.md](docs/PROJECT_PROGRESS.md) | What was built in each phase and what was actually run |
| [docs/DEVELOPMENT_GUIDE.md](docs/DEVELOPMENT_GUIDE.md) | Running, testing, migrations, keeping contracts in sync, troubleshooting |
| [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md) | CI workflows, production compose overlay, migrations, backup/restore, things that are easy to get wrong (nothing has been deployed) |

## Repository layout

```
backend/    FastAPI app, agents, LangGraph workflow, integrations, migrations, scripts, tests
frontend/   React SPA, unit tests, Playwright tests, nginx image
docs/       Architecture, agent workflow, API, schema, integration, deployment, testing and environment guides
knowledge/  Operator instructions and examples for the legal knowledge base (it ships empty)
scripts/    backup, restore and their round-trip test
render.yaml Render Blueprint for the free demo backend (one free web service, no database, no Redis)
frontend/vercel.json   Vercel config: SPA rewrite, security headers, CSP
.github/    CI workflows (backend, frontend, e2e, docker, ops, dependency security, manual live-provider tests) and Dependabot
```

## Future enhancements

* Verified legal knowledge base ingested from official sources by an operator, with a review workflow (the base ships empty on purpose).
* Real-provider validation: run `backend/tests_live` with real keys, tune prompts and cost caps, measure quality on real complaints.
* Official channel integration for NCH / e-Jagriti **only if** a sanctioned interface exists; until then guided manual filing.
* Persistent object storage (S3 or R2) and a worker for the free tier's long jobs; OCR for scanned documents without a server-side engine.
* Multi-language complaints (Hindi and regional languages) and accessibility audit by assistive-technology users.
* Independent security review and a data-protection assessment before any real personal data is accepted.

## Résumé description

**ResolveAI: autonomous consumer-complaint investigation platform** (React, TypeScript, FastAPI, LangGraph, PostgreSQL)  
Built a full-stack system that turns an Indian consumer's complaint into an evidence-backed, human-approved grievance draft. Designed an eight-agent LangGraph workflow (supervisor routing, parallel research branches, checkpointed human-approval interrupts, retries and graceful degradation) where deterministic rules, not the LLM, decide channel and validate every amount, date and citation. Implemented a guest-session demo mode with per-user isolation, abuse limits, automatic expiry and a reset flow; storage and workflow checkpoints in PostgreSQL so the app survives free-tier restarts; JWT auth, upload validation and PII-redacted logs. Backed by 594 backend and 131 frontend tests, browser end-to-end tests, and a CI pipeline; configured for a zero-cost deployment on Vercel, Render and Neon. Provider integrations (Claude, search, OCR, vector store, email) are implemented behind interfaces and tested against fakes; the live demo uses simulated providers.

## Security notes

Never commit `.env` or keys. Provider keys are read on the server only and never reach the browser. Hardening for a public
deployment (headers and CSP, session revocation, audit log, upload scanning interface, data export) is implemented but
**has had no independent security review and no regulatory assessment**; read [docs/SECURITY.md](docs/SECURITY.md) for what is
tested, what is unverified, and the pre-deployment checklist.
