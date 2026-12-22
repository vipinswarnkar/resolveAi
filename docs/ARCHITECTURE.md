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
| `core/` | Settings (pydantic-settings), security (JWT, bcrypt), logging, error types, rate limiter (memory or Redis), audit log and its hash chain, encryption of small secrets |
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
| `rag/` | Parsers, chunking, ingestion, retrieval, lexical rerank, evaluation, and the restricted official-source fetcher |
| `storage/` | File storage behind one interface: local disk, S3-compatible, and an encrypting wrapper |
| `security/` | PII redaction, malware-scan interface and ClamAV adapter |
| `notifications/`, `observability/` | E-mail flows and templates; metrics, usage and tracing |
| `utils/` | File sniffing, HTML-to-text and other small helpers |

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
   draft whose validation did not fail; the owner approves it via `approve-draft`.
6. **Persistence.** LangGraph checkpoints are stored per `thread_id = investigation id`
   (SQLite file by default, Postgres or memory selectable). The latest state is also mirrored
   into the `investigations` table, so a user can leave and return.
7. **No fake government submission.** `GovernmentComplaintProvider` returns
   *guided preparation* packages (checklist, portal URL, field values to copy). The mock
   provider marks any reference number as `SIMULATED`. CAPTCHA/auth is never bypassed.
8. **Portable DB types.** Models use generic SQLAlchemy types (`Uuid`, `JSON`) so tests run on
   SQLite while production uses PostgreSQL.

## Frontend layout (`frontend/src`)

| Path | Contents |
|---|---|
| `api/` | `client.ts` (fetch wrapper, token store, single-flight refresh, `ApiError` with field errors, file download), `hooks.ts` (every TanStack Query hook, cache invalidation, cursor-polled `useInvestigationEvents`), `types.ts` (friendly aliases and typed views of the JSON result blobs), `schema.d.ts` (**generated** from the backend OpenAPI by `npm run gen:api`; CI fails if it drifts) |
| `auth/` | `AuthContext` (session bootstrap, login, logout, session expiry), `ProtectedRoute`, `PublicOnlyRoute` |
| `components/ui/` | Hand-written shadcn-style primitives (Radix + class-variance-authority): button, form fields, card, dialog, tabs, badge, alert, spinner, skeleton, empty state |
| `components/domain/` | Product components: verification and status badges, agent pipeline and activity feed, findings, filing panel, evidence item and uploader, status chart |
| `components/layout/` | App shell (sidebar, mock-mode banner), auth layout, logo, page header |
| `pages/` | One file per screen: Landing, Login / Register / Forgot password, Dashboard, New complaint (6-step wizard), Complaint detail, Investigation workspace, Complaint builder, My complaints, Evidence vault, Resolution tracker, Settings |
| `lib/` | Formatting and small helpers |
| `test/` | Vitest harness (`mockApi`, `renderApp`, fixtures) |

Conventions:

* **One data path.** Pages call hooks; hooks call `api/client.ts`; the types come from the generated schema. There is no
  second source of truth for request or response shapes.
* **Same-origin API.** The Vite dev server and the nginx image both proxy `/api` and `/health` to the backend, so the
  browser makes no cross-origin calls and `VITE_API_BASE_URL` is normally empty. It must be an origin only (the client
  appends `/api/v1`).
* **Real progress only.** The investigation workspace polls `GET .../investigation/events?after=<last id>` while the run
  is `pending` or `running` and renders what the server recorded. There are no timers that fake agent progress.
* **Honest labelling.** `VerificationBadge` renders `verified_source`, `ai_generated`, `needs_verification` and
  `simulated`; an unknown or missing value is shown as *Needs verification*, never as verified.
* **Code splitting.** Signed-in pages are lazy-loaded; the charting library is only fetched with the dashboard.

## Runtime behaviour worth knowing

* **Workflow runtime starts with the app.** `init_workflow_runtime()` builds the checkpointer and compiles the graph
  during FastAPI startup (and in each Celery worker process). The PostgreSQL checkpointer creates its tables with
  `CREATE INDEX CONCURRENTLY`, which waits for every older open transaction. Building it lazily inside a request that
  already holds a database transaction deadlocks against itself, which is how the problem was found. Do not make this lazy.
* **Interrupted runs are recovered on boot** when the runner is in-process (see `AGENT_WORKFLOW.md`).
* **Task runners.** `background` (FastAPI background task; default for local development), `inline` (synchronous;
  tests), `celery` (Redis broker, separate `worker` service; **what `docker compose` uses**, together with the
  PostgreSQL checkpointer so the API and the worker share checkpoints). `GET /health` always answers 200 with a body;
  `GET /health/ready` answers 503 when the database, or Redis in Celery mode, is down, and is what container health
  checks use. Celery was exercised outside Docker against a real Redis, worker and PostgreSQL (see
  `DOCKER_VALIDATION.md`), not yet in automated tests.
* **Reverse proxy and client IPs.** The rate limiter keys on the client address. Behind nginx every request would
  otherwise appear to come from the proxy and share one bucket, so `docker-compose.yml` sets `FORWARDED_ALLOW_IPS` to the
  private ranges so uvicorn honours `X-Forwarded-For` from the nginx container only. Do not publish the API port on a
  public interface in production, because a direct caller could then spoof that header.

## Security

The full statement of what is implemented, tested, unverified and missing is `docs/SECURITY.md`. In short:

* bcrypt passwords; JWT access/refresh tokens with typed claims and a per-user `token_version` (password change/reset or
  "sign out everywhere" invalidates every issued token). Production refuses a default or short (<32) secret and wildcard CORS.
* Ownership is enforced in the repositories; another user's resource is a 404. A test walks every route in the OpenAPI
  document and asserts that all but the documented public ones answer 401 without credentials.
* One pure-ASGI middleware (`core/middleware.py`) sets the request id, resolves the client address (proxy-aware, off by
  default), and adds security headers: nosniff, frame-deny, no-referrer, an API-only CSP, `no-store` on API responses and
  HSTS in production. nginx adds a CSP for the SPA.
* Uploads: extension allow-list, magic bytes, size cap, generated storage names, attachment-only downloads, a pluggable
  malware-scan interface (`security/malware.py`; ClamAV adapter, off by default) and a static PDF active-content flag.
* Audit trail (`core/audit.py`, table `audit_events`), a user-visible activity list, a JSON data export and account deletion.
* Optional HttpOnly refresh cookie with a CSRF guard (`AUTH_REFRESH_COOKIE`, off by default).
* Log redaction; SDK loggers pinned to WARNING so prompts and documents are never written to logs.

Trade-offs you should know about (details in SECURITY.md):

* The access token is still kept in `localStorage`; an XSS bug would expose it for its 30 minutes. Cookie mode protects only
  the refresh token.
* The rate limiter and login lock-out are in-process memory (per worker, reset on restart).
* Refresh tokens are stateless: a stolen one stays valid until it expires, the password changes, or "sign out everywhere".
* Account deletion removes the user's data and files; anonymised-by-design audit rows (user id, truncated IP) remain until
  `AUDIT_RETENTION_DAYS`.

## Ambiguities resolved (documented decisions)

- Workflow runs in a FastAPI background task by default (`TASK_RUNNER=background`); `inline`
  is used by tests and `celery` is supported via `app/workflows/tasks.py` for scale-out.
- "Qwen-compatible" is implemented as an OpenAI-compatible chat adapter (DashScope / vLLM).
- Knowledge-base retrieval in mock mode uses deterministic hashing embeddings and an in-memory
  vector store, behind the same `EmbeddingProvider`/`VectorStore` interfaces Qdrant uses.

## LLM usage tracking and the Supervisor briefing (Phase 2, Stage 3)

Each agent attempt runs inside `usage.collect()`. Provider adapters record one `ProviderCall` per request (tokens,
latency, ok/error type, request id) and the node wrapper stores the sum on the `agent_executions` row, failed
attempts included. Non-retryable provider errors (`retryable=False`, e.g. bad credentials) stop the retry loop at
once. The Supervisor remains deterministic for routing and validation; after validation it requests an optional
briefing that is checked against the state (amounts, legal references, outcome promises) and replaced by a
deterministic note if it fails the check or the provider is unavailable. See `INTEGRATION_GUIDE.md`.

## Legal knowledge base (Phase 2, Stage 5)

`app/rag` holds ingestion (`ingest.py`), deterministic chunking with page/section tracking (`chunking.py`), filtered
retrieval and citation checks (`retrieve.py`) and evaluation (`evaluate.py`). The Rights agent switches on
`embeddings.is_simulated`: mock embeddings use the labelled demo table, real embeddings use the ingested Qdrant
collection only. The package contains no legal content; see `INTEGRATION_GUIDE.md` and `knowledge/README.md`.

## Email and notifications (Phase 2, Stage 7)

`app/notifications` has `templates.py` (eight responsive HTML plus plain-text templates, escaped variables, http(s)-only
links), `service.py` (tokens, queueing, preference/rate/dedupe rules, delivery with retry, dispatch) and `reminders.py`.
Models `EmailToken` and `EmailDelivery` (migration `0003`) hold hashed tokens and the delivery log. Triggers are thin
hooks: `AuthService` (verification, reset, password changed), `runner._after_run` (approval ready), `finalize_node`
(investigation completed) and `SubmissionService.update` (status update). Hooks never raise into the request or the
workflow. See `INTEGRATION_GUIDE.md` for modes, limits and the unverified-live caveat.

## Observability (Phase 2, Stage 9)

Request, investigation, execution and agent ids are context variables stamped onto every log record
(`core/context.py`, `core/logging.py`); JSON logging is optional. `observability/metrics.py` keeps bounded in-process
histograms fed by `usage.record` (provider calls), the ASGI middleware (routes) and the agent node (agent runs).
`observability/tracing.py` maps settings to LangSmith environment variables and hides content by default. `/api/v1/admin/*`
and the `/admin` page expose metadata and aggregates to `ADMIN_EMAILS` accounts. Details and limits: `docs/OBSERVABILITY.md`.

## CI/CD, deployment and live tests (Phase 2, Stages 10 and 11)

Five credential-free workflows (backend, frontend, e2e, docker, dependency security) and one manual, paid, environment-gated
workflow for real-provider tests live in `.github/workflows/`. None deploys anything; the Docker workflow builds with
`push: false`. Python dependencies are pinned in `backend/requirements.lock`, which the image and CI install. The Compose
file runs `db redis qdrant backend worker beat frontend`; run exactly one `beat`. Procedures, pitfalls and the honest status
(no image has been built, no workflow has run on a real runner) are in `docs/DEPLOYMENT_GUIDE.md`; the itemised readiness verdict is
`docs/PRODUCTION_READINESS.md`.

## Phase 3 additions (engineering completion pass)

* **Providers on official SDKs.** Every external call goes through the vendor's own client library, wrapped by one shared
  layer (`integrations/real/_sdk.py`) for retries with backoff, typed errors without URLs or keys, timeouts and one usage record
  per logical call. Constructors accept an injected client so tests put a fake transport under the real SDK.
* **Workflow control.** Parallel research branches, cancellation and resume, state validation between nodes and bounded
  model tool calling are described in `docs/AGENT_WORKFLOW.md`.
* **Cost and privacy controls.** Spend caps are checked before work starts and while an investigation runs; text sent to LLM,
  search and embedding providers passes through PII redaction (`integrations/redacting.py` wraps the providers, so agent code
  cannot bypass it).
* **Sessions.** Single-use refresh tokens in families with reuse detection, optional TOTP MFA, a Redis-capable shared rate limiter,
  and a hash-chained audit log (`docs/SECURITY.md`).
* **Files.** Evidence is stored through the storage interface (local or S3, optionally encrypted), never by path from the
  database layer. Large or multi-page uploads are processed by the task runner while the UI polls.
* **Documents and RAG.** Document intelligence classifies and extracts fields with confidences and links them to the complaint's own
  facts; the knowledge base is fed only by operator-verified official documents (`docs/INTEGRATION_GUIDE.md`).
* **Frontend.** Server-side pagination, search and filters on every list; error, empty and loading states on every screen; an
  axe-core accessibility test across nine screens; the admin page is code-split.
* **Deployment.** A production compose overlay with a one-shot migration job, no published data ports and capability dropping;
  backup and restore scripts with a tested round trip; an `ops.yml` workflow (`docs/DEPLOYMENT_GUIDE.md`).
* **Configuration.** `docs/ENVIRONMENT_VARIABLES.md` is generated from the `Settings` class, and a test fails if a template or the
  reference drifts from it.
