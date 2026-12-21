# ResolveAI

**Autonomous consumer complaint investigation, resolution and tracking for Indian consumers.**

ResolveAI turns a consumer problem into a documented grievance:

> Problem → Evidence → Investigation → Policy research → Consumer-rights analysis →
> Complaint draft → **User approval** → Filing guidance (NCH / e-Jagriti) → Tracking → Escalation

A LangGraph-orchestrated team of eight agents does the investigation; deterministic rules decide
the grievance channel; the user approves everything before it is filed. AI output is always
labelled (verified source vs AI-generated vs simulated), and the app never gives definitive legal advice.

> **Status:** built in stages. Everything runs in `MOCK_MODE=true` with no API keys.
> Mock research/submission results are clearly labelled *simulated* in the UI and API.

## Stack

React · TypeScript · Vite · Tailwind · TanStack Query · React Hook Form · Zod · Recharts  
FastAPI · SQLAlchemy · Alembic · PostgreSQL · JWT · PyMuPDF · LangGraph · Celery/Redis · Qdrant interface

## Quick start

See [docs/DEVELOPMENT_GUIDE.md](docs/DEVELOPMENT_GUIDE.md). Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```bash
cp .env.example .env
docker compose up --build        # db + redis + qdrant + backend + frontend
# API docs: http://localhost:8000/docs   App: http://localhost:5173
```

## Repository layout

```
backend/    FastAPI app, agents, workflows, integrations, migrations, tests
frontend/   React SPA
docs/       Architecture, API, agent workflow, DB schema, integration guide
```
