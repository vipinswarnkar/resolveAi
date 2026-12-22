# Testing guide

What is tested, how to run each suite, and — just as important — what the tests do **not** prove. Counts below are from the
last full run recorded in [PROJECT_PROGRESS.md](PROJECT_PROGRESS.md); they were produced by running the commands shown, not estimated.

## 1. Suites

| Suite | Command (from the repo root) | Needs | Last recorded result |
|---|---|---|---|
| Backend, SQLite | `cd backend && .venv/bin/pytest -q -p no:cacheprovider` | nothing (mock providers, SQLite, in-process queue) | 594 passed, 1 skipped |
| Backend, PostgreSQL 16 | `TEST_DATABASE_URL=postgresql+psycopg://u:p@host:5432/db TEST_CHECKPOINT_BACKEND=postgres pytest -q -p no:cacheprovider` | a **throwaway** database (it is dropped and recreated per test) | 594 passed, 1 skipped (PostgreSQL 16 with the Postgres checkpointer) |
| Backend lint | `cd backend && ruff check app tests tests_live migrations scripts` | | all checks passed |
| Frontend unit and component | `cd frontend && npm test` | | 148 passed (20 files), incl. the in-browser demo engine, the workflow graph and the demo-mode screens |
| Frontend accessibility | included in `npm test` (`src/a11y.test.tsx`, axe-core on 9 screens) | | included above |
| Frontend types / lint / build | `npm run typecheck && npm run lint && npm run build` | | tsc clean; ESLint 0 errors, 4 warnings; build OK; `npm audit` 0 vulnerabilities |
| End to end | `cd frontend && npm run e2e` (see §3) | a running mock-mode API + dev server, Chrome or Playwright's Chromium | 2 passed (Chrome, mock-mode stack) |
| **Demo**: HTTP smoke test | `cd backend && python scripts/demo_smoke.py --api-url http://localhost:8000 [--frontend-origin ...]` | a running API with `DEMO_MODE=true` (PostgreSQL for the full check) | all checks PASS on PostgreSQL 16 through `scripts/start.sh`; also covers CORS, isolation, reset, admin refusal |
| **Demo**: browser journey | `cd frontend && E2E_DEMO=1 E2E_BASE_URL=<built frontend> npx playwright test e2e/demo.spec.ts` | demo-mode API + `npm run build && npm run preview`; set `SCREENSHOT_DIR` to save screenshots | 3 passed (guest journey with approval and reset, refresh on every route and admin bounce, 375 px mobile); zero page errors, console errors or failed API calls |
| **Demo**: deployment files | `cd backend && python scripts/check_deploy_config.py` | nothing | all checks pass (render.yaml, vercel.json, start.sh, env templates; loads the Render environment through the real Settings guards) |
| **Demo**: bundle scan | `cd frontend && npm run build && npm run check:bundle` | nothing | OK; also fails on a build pointing at localhost and on a key-like string (negative-tested) |
| **Frontend-only demo**: engine and UI | `cd frontend && npx vitest run src/demo src/components/domain/AgentGraph.test.tsx` | nothing (the real engine runs under jsdom; `fetch` is made to throw) | 17 passed: five scenarios, schedule and retry, personalisation, persistence, no network use |
| **Frontend-only demo**: browser journey, **no backend** | `cd frontend && VITE_DEMO_MODE=true npm run build && npx vite preview --port 4173`, then `E2E_FRONTEND_DEMO=1 E2E_BASE_URL=http://localhost:4173 npx playwright test e2e/frontend-demo.spec.ts` | Chrome or Playwright's Chromium; **no API, database or keys** | 3 passed. Each test fails on any `/api`, `/health`, off-origin or failed request, any console error or page error |
| **Frontend-only demo**: normal build excludes the engine | `cd frontend && npm run build && ls dist/assets` | nothing | only a tiny `engine.off-*.js` stub; no fixtures, no `resolveai.demo.v1` key |
| **Frontend-only demo**: bundle scan | `cd frontend && VITE_DEMO_MODE=true npm run build && npm run check:bundle` | nothing | OK: no loopback URL, no secret-looking value |
| Backup → restore round trip | `scripts/test_backup_restore.sh` | PostgreSQL client tools and a reachable server (`PG*` variables) | "backup/restore round trip: OK" (PostgreSQL 16) |
| Workflow syntax | `actionlint` | the `actionlint` binary | clean |
| Shell scripts | `shellcheck scripts/*.sh` | `shellcheck` | clean |
| Compose | `docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file <file> config -q` | Docker Compose ≥ 2.24 (no daemon needed) | valid; only the frontend publishes a port |
| Dependency audit | `pip-audit -r backend/requirements.lock --no-deps --disable-pip`, `npm audit --audit-level=high` | network access to the advisory databases | `npm audit` 0; `pip-audit` 1 advisory (Pillow, no fix released, ignored by id in CI) |
| **Live providers (opt-in, paid)** | `cd backend && RESOLVEAI_LIVE_TESTS=1 pytest tests_live -v -rs` | the credentials in §4 | **never run** |

Everything above except the last row needs no credentials and makes no outbound provider call. CI (`backend.yml`) fails if a
provider key is visible in the environment of the ordinary suite.

## 2. What the backend tests cover

| Area | Files | What is asserted |
|---|---|---|
| Authentication, sessions, MFA | `test_auth`, `test_sessions`, `test_mfa`, `test_security` | registration/login, refresh-token rotation and reuse detection, lockout, password reset and e-mail verification, TOTP enrolment and recovery codes, security headers, audit-log hash chain |
| Complaints and evidence | `test_complaints`, `test_pagination`, `test_evidence` | ownership isolation between users, pagination and filters (`status=active`, comma lists, search), upload validation, evidence analysis |
| Workflow | `test_workflow`, `test_workflow_control`, `test_tool_calling`, `test_scenarios`, `test_agents`, `test_briefing` | the 8 agents through the real LangGraph graph with mock providers, parallel branches, conditional routing, interrupt for approval, cancel / resume, retry and error recovery, checkpoint persistence, state validation, tool calling bounds, five end-to-end consumer scenarios |
| Providers (SDK adapters) | `test_llm_providers`, `test_search_grounding`, `test_vector_adapters`, `test_email`, `test_ocr_documents` | each adapter is driven through the **official SDK** against a fake transport: request shape, structured-output validation, retry on 429/5xx, `Retry-After`, timeouts, typed errors that carry no URL or key, one usage record per logical call |
| Real-mode guard | `test_real_mode` | with `MOCK_MODE=false` and no key the app refuses to run and never substitutes mock data; production configuration guards |
| RAG and documents | `test_rag`, `test_rag_parsers`, `test_rag_rerank_fetch_eval`, `test_document_intel_linking` | parsing, chunking, retrieval, reranking, evaluation metrics, the source fetcher's allow-list and redirect checks, document classification, field extraction with confidence, evidence-to-complaint linking |
| Cost and privacy controls | `test_budget`, `test_usage_tracking`, `test_pii`, `test_rate_limit`, `test_storage`, `test_observability` | spend caps, token/cost accounting, PII redaction before provider calls, shared rate limiter (with a fake Redis), local/S3/encrypted storage, log redaction and metrics |
| Docs and templates | `test_docs_and_templates` | `.env*.example` only name real settings; `ENVIRONMENT_VARIABLES.md` is current and complete |
| Gating | `test_live_suite_gating` | the live suite cannot run without an explicit opt-in |

Database-specific behaviour (constraints, indexes, concurrent token rotation, the Postgres checkpointer) is only exercised
by the PostgreSQL run, so run both.

## 3. End-to-end test

`frontend/e2e/journey.spec.ts` registers a user, fills the complaint wizard with an uploaded file, runs the investigation,
approves the draft, records a submission and checks the tracker, in a real browser against the real API in mock mode.

```bash
cd backend
mkdir -p /tmp/e2e
DATABASE_URL=sqlite:////tmp/e2e/e2e.db .venv/bin/alembic upgrade head
MOCK_MODE=true TASK_RUNNER=inline DATABASE_URL=sqlite:////tmp/e2e/e2e.db STORAGE_DIR=/tmp/e2e/storage \
  CHECKPOINT_SQLITE_PATH=/tmp/e2e/storage/checkpoints.sqlite RATE_LIMIT_PER_MINUTE=1000 \
  .venv/bin/uvicorn app.main:app --port 8000 &
cd ../frontend && npx vite --port 5173 --strictPort &
PLAYWRIGHT_CHROME_PATH=/usr/bin/google-chrome npm run e2e      # or: npx playwright install chromium
```

Stop the two background processes afterwards (by their process ids).

## 4. Live-provider tests (you run these)

`backend/tests_live` calls the real services. It does nothing unless `RESOLVEAI_LIVE_TESTS=1`, and each test skips unless its own
credentials are present, so you can enable one provider at a time. Expect small costs.

| Test | Needs |
|---|---|
| Claude | `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` |
| Qwen-compatible | `QWEN_API_KEY`, `QWEN_BASE_URL`, `QWEN_MODEL` |
| Tavily / Google search | `TAVILY_API_KEY` / `GOOGLE_SEARCH_API_KEY` + `GOOGLE_SEARCH_ENGINE_ID` |
| Embeddings + Qdrant | `EMBEDDING_*` and `QDRANT_URL` (the GitHub workflow starts a throwaway Qdrant) |
| Google Vision OCR | `OCR_API_KEY` |
| E-mail | `RESEND_API_KEY` + `EMAIL_FROM` (or SMTP settings) and `LIVE_TEST_EMAIL_TO`, an address you own |
| ClamAV | `CLAMAV_HOST` (+ `CLAMAV_PORT`) |

Or run `.github/workflows/live-providers.yml` manually in a GitHub Environment named `live-providers`. The first live run
is expected to find differences the fakes could not (model ids, account limits, response shapes); treat it as part of the
integration work, not a formality.

## 5. What the tests do **not** prove

- **No real provider has ever been called.** The adapters use the official SDKs and are tested against SDK-level fakes; that
  proves our code handles the documented request/response shapes, not that your account, model id or quota works.
- **No container image has been built and no container run** in the development environment (no registry access). The
  production compose overlay is validated with `docker compose config` and a structural check only.
- **GitHub Actions workflows have not run on a real runner.** They are linted with `actionlint` and their commands were run locally.
- **Output quality is unmeasured.** Tests check structure, grounding rules and the absence of invented citations — not whether a
  real model's complaint letter is persuasive or legally sound. The legal knowledge base is empty until you ingest official
  documents, so retrieval quality has only been evaluated on small synthetic fixtures.
- **Performance and load** have not been tested. **Penetration testing** and an independent security review have not been done.
- **Accessibility** is checked with axe-core on nine screens, which catches a subset of issues; no manual screen-reader or
  keyboard audit has been done.
- **Backups** are tested by a round trip on a scratch database, not against your data or storage.

## 6. Adding tests

- Use `tests/conftest.py` fixtures: `client`, `auth`, `other_auth`, `complaint`. The environment is forced to mock mode with an
  inline task runner and a temporary SQLite database.
- To exercise an adapter, inject the SDK client or transport through its constructor (see `tests/test_search_grounding.py`);
  do not patch network libraries globally.
- For provider failures use `MockLLMProvider(fail_first=...)`, `factory.set_override` / `clear_overrides`, and
  `config.get_settings.cache_clear()` after changing settings.
- Change an API route or schema → regenerate the contracts (`docs/DEVELOPMENT_GUIDE.md`, "Keeping the contract in sync"), or CI fails.
- Change or add a setting → `python backend/scripts/gen_env_docs.py` and give it a comment in `config.py`.
