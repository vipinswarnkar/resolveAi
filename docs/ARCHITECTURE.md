# ResolveAI Architecture

ResolveAI is an evidence-driven consumer grievance investigation platform for Indian consumers.
It is **not** a chatbot: a LangGraph-orchestrated team of agents investigates a complaint,
a deterministic rules engine decides routing and eligibility, and nothing is filed without
explicit user approval.

## High-level components

```
React SPA (Vite)  ──HTTP/JSON──▶  FastAPI (/api/v1)
                                   │
        ┌──────────────────────────┼───────────────────────────────┐
        ▼                          ▼                               ▼
  Services layer            Workflow runner                 Repositories
  (auth, complaints,        (LangGraph supervisor +         (SQLAlchemy ORM,
  evidence, drafts,          8 agents, checkpointer,         ownership-scoped
  submissions)               event log)                      queries)
        │                          │                               │
        └──────────┬───────────────┘                               ▼
                   ▼                                          PostgreSQL
        Integration interfaces (providers)
   LLMProvider · SearchProvider · OCRProvider · EmbeddingProvider ·
   VectorStore · GovernmentComplaintProvider · NotificationProvider
        │                                   │
   Mock implementations              Real implementations
   (MOCK_MODE=true, default)         (MOCK_MODE=false, need credentials)
```

## Backend layout (`backend/app`)

| Package | Responsibility |
|---|---|
| `core/` | Settings (pydantic-settings), security (JWT, bcrypt), logging, error types, rate limiter |
| `db/` | Engine/session, declarative base |
| `models/` | SQLAlchemy models |
| `schemas/` | Pydantic request/response models (the API contract) |
| `repositories/` | Data access. Every query for user-owned data is scoped by `user_id` |
| `services/` | Business logic (complaints, evidence, drafts, submissions, dashboard) |
| `api/` | FastAPI routers and dependencies |
| `integrations/` | Provider interfaces, mock providers, real provider adapters, factory |
| `agents/` | The eight agents, each with input/output schemas, instructions, tools |
| `workflows/` | LangGraph state, graph, checkpointer, runner, event recording |
| `rules/` | Deterministic eligibility/routing rules and the consumer-law knowledge base |

## Key design decisions

1. **Mock-first, fail-loud real mode.** `MOCK_MODE=true` wires mock providers everywhere.
   `MOCK_MODE=false` wires real adapters; a missing credential raises
   `ProviderConfigurationError` (HTTP 503). There is never a silent fallback to fake data.
2. **Deterministic rules decide, the LLM explains.** Channel routing, prerequisites and the
   limitation-period check live in `rules/` as pure functions. The Eligibility agent calls them
   and only asks the LLM to phrase the rationale.
3. **Verified vs AI-generated.** Every finding carries `verification_status`
   (`verified_source`, `ai_generated`, `needs_verification`, `simulated`) and a `confidence`.
   Legal references only come from the curated knowledge base; if a source is missing the
   finding is flagged `needs_verification`. The system never claims to give legal advice.
4. **Real execution events.** Each agent run writes an `AgentExecution` row and a workflow
   event. The frontend polls `/investigation/events`; there are no frontend timers.
5. **Human-in-the-loop.** The graph interrupts before filing. Resuming requires an approved
   `ComplaintDraft`, which only the authenticated owner can create via `approve-draft`.
6. **Persistence.** LangGraph checkpoints are stored per `thread_id = investigation id`
   (SQLite file by default, Postgres or memory selectable). The latest state is also mirrored
   into the `investigations` table, so a user can leave and return.
7. **No fake government submission.** `GovernmentComplaintProvider` returns
   *guided preparation* packages (checklist, portal URL, field values to copy). The mock
   provider marks any reference number as `SIMULATED`. CAPTCHA/auth is never bypassed.
8. **Portable DB types.** Models use generic SQLAlchemy types (`Uuid`, `JSON`) so tests run on
   SQLite while production uses PostgreSQL.

## Frontend layout (`frontend/src`)

`pages/` (route screens), `components/` (UI kit + feature components), `layouts/`,
`services/` (typed API client), `hooks/` (TanStack Query hooks), `types/` (mirrors backend
schemas), `context/` (auth), `routes/` (router + protected routes), `utils/`.

## Security

- bcrypt password hashing; JWT access + refresh tokens (typed claims).
- Ownership enforced in repositories (`WHERE user_id = :me`); other users' resources return 404.
- Upload validation: extension + MIME + magic-byte sniffing, size cap, sanitized filenames,
  server-generated storage names, files never served from a static path.
- CORS allow-list from settings; secrets only via environment; `.env` is git-ignored.
- Logs never contain passwords, tokens or document contents.
- Rate limiting on auth endpoints.

## Ambiguities resolved (documented decisions)

- Workflow runs in a FastAPI background task by default (`TASK_RUNNER=background`); `inline`
  is used by tests and `celery` is supported via `app/workflows/tasks.py` for scale-out.
- "Qwen-compatible" is implemented as an OpenAI-compatible chat adapter (DashScope / vLLM).
- Knowledge-base retrieval in mock mode uses deterministic hashing embeddings and an in-memory
  vector store, behind the same `EmbeddingProvider`/`VectorStore` interfaces Qdrant uses.
