# ResolveAI

**Autonomous consumer complaint investigation, resolution and tracking for Indian consumers.**

ResolveAI turns a consumer problem into a documented grievance:

> Problem → Evidence → Investigation → Policy research → Consumer-rights analysis →
> Complaint draft → **your approval** → Filing guidance (company / NCH / e-Jagriti) → Tracking → Escalation

A LangGraph workflow of eight agents does the investigation. Deterministic rules, not the language model, decide which
channel to use. Every AI-produced finding is labelled (*verified source*, *AI generated*, *needs verification*,
*simulated*), and nothing is filed without your explicit approval. ResolveAI is not a law firm and does not give legal advice.

## What works today

Everything below runs with **no API keys** in `MOCK_MODE=true` (the default), end to end through the real API, database
and LangGraph workflow:

* Register, log in, protected routes, profile and account deletion.
* Six-step new-complaint wizard, with evidence upload (text, PDF, images) and validation.
* Evidence vault: extraction of amounts, dates and references, consistency checks, missing-evidence hints, download, reprocess, delete.
* Investigation workspace: the eight agents run with retries, graceful degradation and checkpoints; the live activity
  feed is the server's real event log (no front-end timers); the run pauses to ask for missing information and again for your approval.
* Complaint builder: five draft types, validation against your own facts, editing with version history, regeneration, export.
* Filing preparation: checklist, portal link, copy-ready fields, follow-up plan; you record the reference number yourself.
* Resolution tracker: status changes, follow-ups and reminders, company responses, escalation; dashboard statistics from the database.

Five realistic example complaints are included (see below).

## What is simulated, and what is not verified

Please read this before trusting any output.

| Area | State |
|---|---|
| Web research, OCR, embeddings, LLM in mock mode | **Simulated.** Deterministic mock output, always labelled `[SIMULATED]` in the UI and API. Not real research. |
| Legal references | Come only from a small hand-curated knowledge base, and every item is marked **needs verification**. Check any citation with the official text or a legal professional before relying on it. |
| Limitation periods, jurisdiction limits, 7-day and 30-day wait rules | Indicative figures and product heuristics, flagged as such. They are not legal deadlines. |
| NCH and e-Jagriti | **Not integrated.** There is no assumed public API. The app prepares guidance and you file on the portal yourself, completing login, OTP and CAPTCHA. Mock mode can produce a *simulated* reference number for demonstration. |
| Real provider adapters (Claude, Qwen, Tavily, Google Search, Google Vision OCR, embeddings, Qdrant, SMTP) | Written to the vendors' documented request shapes, **never run against the live services.** Tests only prove that a missing credential is a clear error. Expect to adjust them. |
| Email | Verification, password reset and notification emails are implemented (SMTP or Resend, async, rate limited, logged). **Tested against fakes and mocked transports only; no real message has been sent.** Mock mode sends nothing. Reminders need Celery beat or cron. |
| Docker images, nginx image, GitHub Actions workflows | Written but **not run**: no image was built (registry unreachable from the sandbox) and no workflow ran on a real runner. The workflows pass `actionlint` and their commands were run locally. |
| Two API endpoints (`GET .../submissions`, `GET .../follow-ups`) | Implemented and tested but not used by the UI, which reads the same data from the tracker endpoint. |

When `MOCK_MODE=false`, a provider with a missing credential fails with HTTP 503 `provider_not_configured`. There is no
silent fallback to fake data.

## Quick start (no Docker, no keys)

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

With Docker: `cp .env.example .env && docker compose up --build` (App `:5173`, API `:8000`). The compose setup is
unverified; see the development guide.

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
cd backend  && pytest -q tests          # 381 tests, SQLite, mock providers, ~2 min, no network
cd frontend && npm test                 # 81 Vitest tests
cd frontend && npm run e2e              # Playwright journey against a live mock-mode backend
```

The backend suite also passes against PostgreSQL 16 including the LangGraph Postgres checkpointer
(`TEST_DATABASE_URL`, `TEST_CHECKPOINT_BACKEND=postgres`; see the development guide). The opt-in suite that calls real providers (`backend/tests_live`, never run so far) is described in the integration guide. Details of what the tests do and do
not prove are in [docs/DEVELOPMENT_GUIDE.md](docs/DEVELOPMENT_GUIDE.md).

## Stack

React 19 · TypeScript · Vite · Tailwind · Radix-based UI components · TanStack Query · React Hook Form · Zod · Recharts ·
Lucide  
FastAPI · SQLAlchemy · Alembic · PostgreSQL / SQLite · JWT · PyMuPDF · LangGraph · Celery / Redis · Qdrant  
Docker · GitHub Actions · Pytest · Vitest · Playwright

## Documentation

| Document | Contents |
|---|---|
| [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) | Logs, ids, metrics, operations page, optional tracing, what is not covered |
| [docs/SECURITY.md](docs/SECURITY.md) | Implemented controls, unverified items, known gaps, deployment checklist |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, design decisions, frontend layout, security and known limits |
| [docs/AGENT_WORKFLOW.md](docs/AGENT_WORKFLOW.md) | The graph, each agent, routing rules, checkpoints, retries, anti-hallucination controls |
| [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) | Conventions, error codes and the generated endpoint table |
| [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | Relationships and the generated table reference |
| [docs/INTEGRATION_GUIDE.md](docs/INTEGRATION_GUIDE.md) | Provider interfaces, configuration, what is verified, adding a provider |
| [docs/DEVELOPMENT_GUIDE.md](docs/DEVELOPMENT_GUIDE.md) | Running, testing, migrations, keeping contracts in sync, troubleshooting |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | CI workflows, compose deployment, things that are easy to get wrong, upgrades, backups (nothing has been deployed) |

## Repository layout

```
backend/    FastAPI app, agents, LangGraph workflow, integrations, migrations, scripts, tests
frontend/   React SPA, unit tests, Playwright tests, nginx image
docs/       Architecture, agent workflow, API, schema, integration and development guides
.github/    CI workflows (backend, frontend, e2e, docker, dependency security) and Dependabot
```

## Security notes

Never commit `.env` or keys. Provider keys are read on the server only and never reach the browser. Hardening for a public
deployment (headers and CSP, session revocation, audit log, upload scanning interface, data export) is implemented but
**has had no independent security review and no regulatory assessment**; read [docs/SECURITY.md](docs/SECURITY.md) for what is
tested, what is unverified, and the pre-deployment checklist.
