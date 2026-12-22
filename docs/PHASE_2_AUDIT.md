# Phase 2 Audit

Audit of the repository as of commit `6459039` (end of Phase 1), written before any Phase 2 change. Every finding cites
the file it came from. "Verified" means something was run and observed; "read" means found by reading the code only.

Severity: **High** = wrong or unsafe in real use, **Medium** = limits real use, **Low** = polish.

## 1. What works and is verified

| Area | Evidence |
|---|---|
| Whole product in `MOCK_MODE` | 96 backend tests (SQLite and PostgreSQL 16), 50 frontend tests, Playwright journey, clean-room quick start |
| LangGraph graph, `interrupt()` pauses, retries, degradation, checkpoint resume | `tests/test_workflow.py`; resume survives an in-process runtime reset |
| Deterministic routing and eligibility, hallucination guards (draft validator, kb-id filtering, substring-checked policy excerpts) | `tests/test_agents.py`, `tests/test_scenarios.py` |
| Real mode refuses to run without credentials (HTTP 503) | `tests/test_real_mode.py` |
| Ownership isolation (other users get 404) | `test_ownership_is_enforced_everywhere` and related |
| Migrations on SQLite and PostgreSQL, round trip and `alembic check` | run in Phase 1 |
| Generated API and schema docs kept in sync by CI | `scripts/gen_reference.py --check` |

All of this must keep passing. Mock mode is the baseline for every stage.

## 2. Findings

### 2.1 Real provider adapters are thin and unproven (High)

All real adapters together are 360 lines (`app/integrations/real/`). They were written to vendor request shapes and have
**never been called against a live service** (read; no credentials exist in this environment).

| Adapter | Gaps found |
|---|---|
| `llm.py` Claude / Qwen | One re-prompt on invalid JSON is the only retry. **No retry for timeouts, 429 or 5xx; no `Retry-After` handling.** Errors drop the HTTP status and body (`"Claude request failed: HTTPStatusError"`), so a bad key, a quota error and an outage look alike. **No token usage or cost captured.** `max_tokens` is hard-coded to 4096 for Claude and unset for Qwen; temperature is hard-coded to 0.1 for Qwen and unset for Claude; none are configurable. A truncated response (`stop_reason: max_tokens`) is not detected and is re-prompted as "invalid JSON". Hand-written `httpx` calls rather than the vendor SDK. |
| `search.py` Tavily / Google | No retries. **No domain filtering or prioritisation** (Tavily supports `include_domains`; none is passed). Results are not classified as official or secondary. Items with an empty `url` are returned as results. Google CSE confidence is a constant 0.5. |
| `ocr.py` Google Vision | **Confidence is hard-coded to 0.8 whenever any text came back**, which is invented. Vision returns real per-word and per-block confidence that is discarded. Images only; no page index. |
| `vector.py` embeddings | No batching, no retries, `dimension` is only known after the first call. |
| `vector.py` Qdrant | `_ensure` treats **any** HTTP error on the collection probe (including 401 and 5xx) as "collection missing" and tries to create it. Uses the older `/points/search` path. No filter-field indexes. Collection names and distance are fixed. |
| `notify.py` SMTP | Always calls `starttls()`, so port 465 (implicit TLS) and plain local test servers fail. Plain text only; no HTML, no retry. **Not called by any product flow.** |

### 2.2 The legal knowledge base is unverified generated content (High)

`app/rules/knowledge_base.py` holds 16 entries (Consumer Protection Act 2019 sections, E-Commerce Rules, jurisdiction
rules, portal guidance) **written from model memory in Phase 1**. They are labelled `needs_verification` and never
shown as verified, and URLs are only site homepages (`indiacode.nic.in`, `consumeraffairs.nic.in`), not deep links.
But the section numbers, titles and summaries have not been checked against the official text by anyone. Phase 2 Stage 5
forbids populating the legal knowledge base with unverified generated content, so this table must not be what real mode
retrieves from. See the plan in section 4.

### 2.3 Docker and Compose (High; read only, no daemon here)

`docker-compose.yml` and `backend/Dockerfile`:

* **Celery is effectively unused.** Only the `worker` service sets `TASK_RUNNER=celery`; the `backend` service takes
  `TASK_RUNNER=background` from `.env.example`, so it runs investigations itself and the worker would sit idle. The
  worker is also behind `profiles: ["celery"]`, so plain `docker compose up` never starts it.
* **Backend and worker share one SQLite checkpoint file on a shared volume** (`/data/storage/checkpoints.sqlite`).
  Compose should use the PostgreSQL checkpointer; `CHECKPOINT_BACKEND=postgres` is not set.
* **Database, Redis and Qdrant are published on host ports** (5432, 6379, 6333). PostgreSQL uses the password
  `resolveai`; Redis and Qdrant have no authentication. On a server this exposes them.
* No health checks for backend, redis, qdrant or frontend; `depends_on` for redis and frontend only waits for "started".
* No restart policies. `qdrant/qdrant:latest` is unpinned. Image base is Python 3.12 while development used 3.13.
* `env_file: [.env]` makes `docker compose config` fail when `.env` is absent.
* The container runs migrations in the start command with no guard for several replicas starting at once.
* Dockerfile has no `HEALTHCHECK`, no multi-stage build, and installs unpinned dependencies.

### 2.4 Dependencies are not reproducible (Medium)

`backend/requirements.txt` has only `>=` lower bounds and there is no lock file, so CI and images can change under us.
The frontend has `package-lock.json`. There is no dependency vulnerability scan anywhere.

### 2.5 Authentication and security (High to Medium; read)

* **Tokens are stateless and never revoked.** There is no logout on the server, no refresh-token rotation or reuse
  detection, and changing a password does not invalidate existing tokens. A stolen refresh token works for 7 days.
* **No email verification, no password reset.** The "Forgot password" screen is UI only. Accounts can be created with
  any address.
* Tokens live in `localStorage` (documented trade-off). No cookie option, hence no CSRF design yet.
* **No security headers on the API** (only nginx adds some; no Content-Security-Policy anywhere).
* **No audit log** of security-relevant events (login, password change, export, delete, approval, filing).
* **No data export** for the user; only deletion exists.
* Rate limiting is in-process memory, per process, and covers only register, login and refresh.
* Uploads: extension, magic-byte and size checks exist; there is **no malware-scanning hook**.
* No request or correlation ID on API requests.
* Production guard only rejects the default JWT secret; it does not enforce length, CORS, HTTPS or `MOCK_MODE=false`.

### 2.6 Workflow and Celery behaviour (Medium; read)

* The Celery task has `max_retries=0` and `acks_late=True`. If a worker dies mid-run the broker redelivers the message,
  which can **re-execute a run that already partly ran**. Interrupted-run recovery (added in Phase 1) is skipped for
  Celery, so a run whose worker died can stay `running` forever.
* The workflow only calls the LLM from synchronous code; long LLM calls block a background thread. Acceptable at this scale.
* `Supervisor` uses no LLM. Phase 2 lists it among agents that should use model reasoning; that needs a deliberate,
  bounded role (see section 4) rather than letting a model change routing.

### 2.7 Document intelligence (Medium)

`services/extraction.py` already handles PDF text, scanned-PDF OCR (rasterised with PyMuPDF), images, `.eml` and text.
Gaps:

* Text from pages is concatenated, so **page references are lost**.
* Scanned PDFs are OCR'd for only the first 5 pages **silently** (`MAX_OCR_PAGES`). Nothing tells the user the rest was skipped.
* A PDF with a text layer of 30 or more characters is treated as fully digital, so mixed documents lose their scanned pages.
* Only images get an OCR confidence (and it is the invented 0.8); there is no per-field confidence.
* Extraction is regex-based (`agents/evidence.py`), which is deliberate for grounding, but there is no document-type
  classification into invoice / receipt / warranty / email beyond the user's chosen category, and no extraction
  review flow for low confidence values.
* Processing runs during the upload request. Large files are not processed in the background.

### 2.8 Observability (Medium)

* `agent_executions` records name, status, attempt, summaries, start and completion times. **No duration, no provider
  latency, no token or cost data, no provider name or model.**
* Logs are plain text lines (`logger.info("... user_id=%s")`), not structured, with no investigation or execution IDs.
* No metrics, no tracing, no developer monitoring view. LangSmith is not wired.

### 2.9 Frontend (Low to Medium)

* No ESLint configuration, so a "frontend lint" CI job cannot exist yet.
* Settings notification toggles are stored but do nothing (no email flow).
* `vite.config.ts` uses `__dirname`, which Vite warns will stop working with the native config loader.
* There is no admin or monitoring UI (and none should be mixed into the user pages).

### 2.10 Continuous integration (Medium)

One workflow (`ci.yml`) with backend, frontend and e2e jobs. Missing: frontend lint, Docker image builds, dependency
audits, a separate opt-in workflow for live provider tests. **It has never run on GitHub.**

### 2.11 Architectural inconsistencies

* `integrations/base.py` has no place for **usage** (tokens, cost, latency) on provider results, so Stage 3 and 9 both
  need an interface change; doing it once avoids rework.
* The knowledge base is both a retrieval source and the place where "verified" is decided; real RAG needs those
  separated (document store with provenance versus curated pointers).
* Source metadata exists on `SourceRef`, but there is no common source model shared by policy research, rights
  research and RAG (title, URL, type, retrieved date, excerpt, relevance, verification status).

## 3. Not in this environment

* No LLM, search, OCR, embedding or SMTP credentials, so **no live provider call can be made**; live verification will be
  reported as pending.
* The shell has no general internet access (package registries and GitHub only), so live APIs and official legal sites
  cannot be reached from code here.
* A Docker CLI exists; whether a daemon runs is rechecked in Stage 2.

## 4. Recommended implementation order

Ordered so each stage builds on the previous one and nothing needs rework.

1. **Provider usage and error model** (start of Stage 3): add a `Usage` record (provider, model, input/output tokens,
   cost estimate, latency, attempts) to the LLM/search/OCR/embedding interfaces. Stages 3, 6, 9 and 11 all use it.
2. **Stage 2, infrastructure:** fix Compose (Celery wired, PostgreSQL checkpointer, health checks, no public data
   ports, restart policies), validate with `docker compose config`, and document what only a daemon can confirm.
3. **Stage 3, LLM:** retries with backoff and `Retry-After`, typed errors, configurable model parameters, usage and cost,
   truncation detection; Supervisor gets a bounded explanatory role only.
4. **Stage 4, search and sources:** shared source model, domain prioritisation (official first), grounding validator.
5. **Stage 5, RAG:** document ingestion pipeline and evaluation. **Real mode retrieves from ingested official documents
   only**; the 16-entry hand-written table stays only as a clearly labelled mock-mode and demo index, and the ingestion
   tool is the supported way to add real text. No legal text will be generated or "filled in" by me.
6. **Stage 6, documents:** page-aware extraction, honest confidence, truncation warnings, low-confidence review.
7. **Stage 7, email** (needs token tables, so after the schema work above) and **Stage 8, security**, which share the
   token and audit tables and the cookie/CSRF decision.
8. **Stage 9, observability** reads the usage records from stage 1; **Stage 10, CI**; **Stage 11, live-test suite**;
   **Stage 12, final audit**.

Rules that apply to every stage: keep `MOCK_MODE` fully working, never fall back to mock output in real mode, keep API
contracts backward compatible (new fields optional), and mark anything that could not be exercised live as pending.

---

## 5. Status at the end of Phase 2 (2026-12-22)

The sections above are the findings **as they stood before any Phase 2 change** and are left unedited. This is where each
one ended up. "Resolved" means a change was made **and tested at the level stated**; it does not mean live-verified.
The full verdict is in [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md).

| Finding | Status |
|---|---|
| 2.1 Thin, unproven provider adapters | **Resolved in code, not live**: retries with `Retry-After`, typed errors, configurable parameters, truncation detection, usage and cost, domain-aware search, honest OCR confidence, Qdrant error handling, SMTP TLS modes and HTML. Tested against mocked transports. **Still never run against a real service**; an opt-in live suite exists and has not been run |
| 2.2 Unverified generated legal content | **Resolved**: real mode retrieves only from operator-ingested official documents; the base starts empty; the hand-written table is mock-only. **Open**: someone must supply and verify the real documents |
| 2.3 Docker and Compose | **Resolved in the file, not built**: Celery wired, PostgreSQL checkpoints, health checks, restart policies, localhost-bound data ports, pinned Qdrant, beat service, no-`.env` start. **No image has been built or run** (registry blocked) |
| 2.4 Reproducible dependencies | **Resolved for Python** (`requirements.lock`, suite run inside it, audited) and already true for npm. Hashes are not used; the lock is refreshed by hand |
| 2.5 Authentication and security | **Mostly resolved and tested**: revocable sessions, lockout, headers/CSP, request ids, audit log, data export, malware-scan interface, upload checks, production guards, email verification and reset. **Open** (see PRODUCTION_READINESS section 5): refresh-token rotation, access token in `localStorage`, distributed rate limiting, MFA, CAPTCHA, encryption at rest |
| 2.6 Workflow and Celery | **Resolved**: at-most-once delivery, stale-run recovery for Celery, bounded Supervisor briefing that does not influence routing |
| 2.7 Document intelligence | **Resolved in code**: page-aware extraction, mixed documents, explicit truncation warnings, honest confidence, classification, low-confidence review, background processing for large files. Real OCR quality not live-tested |
| 2.8 Observability | **Resolved and tested**: durations, provider latency, tokens, retries, structured logs with ids, metrics, optional content-safe tracing, admin page. Metrics are per process |
| 2.9 Frontend | **Resolved**: ESLint added (0 errors, 8 advisory warnings), notification preferences wired to the email flows, `vite.config.ts` no longer uses `__dirname`, admin UI separate from user pages |
| 2.10 CI | **Resolved as files**: split workflows, image builds, dependency audits, opt-in live workflow. `actionlint` clean; **never run on GitHub** |
| 2.11 Architecture | **Resolved**: usage records on every provider call; a shared source model; the knowledge base separated from retrieval |

Verified on the final tree: backend 381 passed on SQLite and on PostgreSQL 16 (also inside the locked environment),
frontend 81 passed, Playwright 2 passed, `ruff`, ESLint (0 errors), `tsc`, `actionlint`, `docker compose config`, generated
docs and API contract in sync, `npm audit` 0, `pip-audit` 1 accepted advisory with no fix available.

