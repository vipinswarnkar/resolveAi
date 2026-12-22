# Project progress

A factual log of what was built in each phase and what was actually executed. For the itemised readiness verdict see
[PRODUCTION_READINESS.md](PRODUCTION_READINESS.md); for what only you can do see [USER_ACTION_CHECKLIST.md](USER_ACTION_CHECKLIST.md).

## Status in one paragraph

ResolveAI is a complete application that works end to end in mock mode and is wired, through official SDKs, to every external
provider it needs. **No real provider has been called, no container image has been built, no GitHub Actions workflow has run
on a real runner, the legal knowledge base is empty, and no independent security, legal or regulatory review has happened.**
It is not ready for public use.

## Phases

| Phase | Scope | Final commit |
|---|---|---|
| 1 | Backend, frontend, eight-agent LangGraph workflow, drafting and approval, tracking, mock providers, docs, Docker and CI definitions | `6459039` (docs) |
| 2 | Production readiness and real AI integration: audit, real LLM/search/OCR/RAG/email adapters, security hardening, observability, split CI, live-test suite, readiness report | `ba60197` |
| 3 | Engineering completion pass (below) | see `git log` (the commit that adds this file is the last of the phase) |

## Phase 3 in detail

| Area | Delivered | Evidence (what actually ran) |
|---|---|---|
| LangGraph | Parallel research branches; conditional routing; cancel and resume; retry policies and recovery; state validation between nodes; bounded model tool calling; persistent checkpoints in SQLite or PostgreSQL | `test_workflow*`, `test_tool_calling`, five scenario tests; PostgreSQL checkpointer run |
| Providers | Anthropic, Qwen-compatible, Tavily, Google Custom Search, embeddings, Qdrant, Google Vision, Resend rebuilt on **official SDKs**; Tesseract OCR; S3 storage; one shared retry / error / usage layer | Adapter tests with fake transports under the real SDKs; Tesseract test with the real binary; S3 against moto. **No live call** |
| Document intelligence | Classification, field extraction with confidence, evidence-to-complaint linking, HTML and e-mail export support | `test_ocr_documents`, `test_document_intel_linking`, `test_evidence` |
| RAG | Parsers (PDF, DOCX, HTML, text), chunking, retrieval, lexical rerank, evaluation with comparison, restricted official-source fetcher with a draft manifest. **No legal text was created or bundled** | `test_rag*`. The fetcher has not reached a real government site |
| Backend | Pagination with `X-Total-Count`, status filters, vault search, storage interface (local, S3, encrypted), cancel/resume endpoints, composite indexes, maintenance job | `test_pagination`, `test_complaints`, `test_storage`; migrations 0005 and 0006 on PostgreSQL |
| Security | Refresh-token rotation with reuse detection, TOTP MFA, Redis-capable rate limiter, PII redaction, spend caps, hash-chained audit log, config guards (including `FRONTEND_BASE_URL` in production) | `test_sessions`, `test_mfa`, `test_pii`, `test_budget`, `test_rate_limit`, `test_real_mode`. No penetration test |
| Frontend | Audit of every page; server-side paging and search; evidence intelligence panel; cancel/resume; axe-core test of 9 screens; code-split admin | 115 Vitest tests, `tsc`, ESLint (0 errors, 4 advisory warnings), build, 2 Playwright journeys |
| Deployment | Production compose overlay (no published data ports, required secrets, one-shot migrate job, dropped capabilities, restart and memory limits); `.env.production.example`; backup and restore scripts with checksums and a no-overwrite rule; `ops.yml`; Tesseract build argument | `docker compose config`, `actionlint`, `shellcheck`, backup → restore round trip on PostgreSQL 16. **No image built** |
| Documentation | README, ARCHITECTURE, AGENT_WORKFLOW, API_DOCUMENTATION, DATABASE_SCHEMA, INTEGRATION_GUIDE, DEPLOYMENT_GUIDE, SECURITY, TESTING_GUIDE, ENVIRONMENT_VARIABLES (generated), PRODUCTION_READINESS, USER_ACTION_CHECKLIST | Generated docs checked in tests; `gen_reference --check` and `gen_env_docs --check` up to date |

## Final verification run (end of Phase 3)

All of these were executed in this environment on the final tree; nothing is carried over from earlier runs.

| Check | Result |
|---|---|
| Backend, SQLite | 572 passed, 1 skipped |
| Backend, PostgreSQL 16 (+ Postgres LangGraph checkpointer) | 572 passed, 1 skipped |
| `ruff check app tests tests_live migrations scripts` | all checks passed |
| `backend/tests_live` without credentials | 13 skipped (collects; opt-in gate works) |
| Frontend `tsc`, ESLint, Vitest, build | clean; 0 errors / 4 warnings; 115 passed; built |
| Playwright e2e (system Chrome, mock-mode API) | 2 passed |
| `actionlint`, `shellcheck scripts/*.sh` | clean |
| `docker compose ... config` with the production overlay | valid; exactly one published port (frontend) |
| `scripts/test_backup_restore.sh` on PostgreSQL 16 | "backup/restore round trip: OK" |
| `npm audit` / `pip-audit` | 0 / 1 known advisory (Pillow, no fixed release; ignored by id in `security.yml`) |

The one skipped backend test is the opt-in live-suite gate. Not run, because it cannot be here: anything against a live
provider, any Docker build or container, any GitHub Actions run, any load or penetration test.

## Bugs found by the verification itself (fixed)

Kept here because they show what the tests are for: the production env template named a variable the code never reads
(`PUBLIC_APP_URL`), which would have mailed `localhost` links (now `FRONTEND_BASE_URL`, with a startup guard and a test that compares
templates to the real settings); a refused file restore used to leave a half-restored database behind (checks now run first); an
SDK parse failure surfaced as a retried generic error (now a non-retryable output error); `CardTitle` produced an
accessibility heading-order violation; the vault searched only company, not title.

## Known remaining engineering gaps (not blocked on you)

* Sign-up bot protection inside the app (intentionally left to the edge; see SECURITY.md).
* Per-account login lockout is per process.
* "One active investigation per complaint" is a service-level check, not a database constraint.
* Access token lives in `localStorage`.
* Metrics are per process; no alerting or log shipping.
* 4 React-Compiler advisory ESLint warnings remain (AuthContext, Builder, hooks).
* Page bundles above 500 kB before gzip (largest: index 505 kB, 158 kB gzipped).

## Independent audit (after Phase 3)

A second pass by a reviewer who did not trust the earlier reports: a fresh clone of `origin/main`, a clean virtualenv built from
`requirements.lock`, the whole backend suite (570 passed there, before the fixes), and probing of a live mock-mode server.

| Probe | Result |
|---|---|
| 28 security probes on a live server: anonymous access to every route, cross-user access (IDOR) on every complaint and evidence sub-resource, path-traversal and NUL file names, executable and mismatched uploads, oversize upload, HTML-with-script upload (served as attachment, script removed from extracted text), `alg=none` / tampered / wrong-type JWTs, SQL-looking `q`/`status`/`sort`, mass assignment on register and PATCH, enumeration through forgot-password and login, CORS from a foreign origin, junk and giant bodies, login rate limit | all passed |
| Full mock flow through the API (register, complaint, evidence, investigate, approve, export, record filing, tracker, dashboard) and the browser journey | works |
| Every real provider with and without credentials | each fails loudly with the missing variable names, and builds when the variables are present (no network call made) |
| UI crawl: log in through the browser, click every control on every page | no console errors apart from expected "not found yet" 404s; two forms did nothing when submitted empty (fixed) |
| Frontend URLs against the OpenAPI document | every API path the UI calls exists |

**Defects found and fixed**

| Defect | Fix |
|---|---|
| Recording the same filing twice created a second record and a second set of reminders | `409 conflict` for the same channel and reference number |
| A draft in Hindi (or any non-Latin script) exported to PDF with every such character replaced by `?` | PDF export now refuses with an explanation and points to the text export; typographic quotes, dashes and the rupee sign are mapped to ASCII |
| Tracker "Add reminder" and "Save update" did nothing, with no message, when submitted empty | They now say what is missing; component tests added (the Tracker had no tests) |
| nginx: `add_header` inside `/assets/` silently dropped the security headers on JavaScript and CSS; `index.html` had no revalidation after a deploy | `expires` instead of `add_header`; CI now asserts both. **Not run: no nginx or Docker here** |
| Development compose published the frontend on every interface while using the well-known development JWT secret | Bound to `127.0.0.1` |
| Five packages imported directly were not declared in `requirements.txt` (they arrived only as transitive dependencies) | Declared; the lock's versions did not change |
| The backend CI job did not run when only `.env*.example` or the generated env reference changed, although a test depends on them | Path filters widened; the env reference check also runs in the reference-docs job |

**Not fixed, by decision** (see PRODUCTION_READINESS.md): four React-Compiler advisory lint warnings; the app does not require an
approved draft before the user records a filing they made themselves (it records the user's own action; nothing is submitted);
the PDF cannot render Indian scripts until a Unicode font is bundled.

---

## Phase 5: free live demo and showcase

Goal: a public, zero-cost demo that a recruiter can use without signing up, on Vercel Hobby (frontend), Render Free (backend) and
Neon Free (PostgreSQL), without removing any production capability. **Nothing has been deployed**; every item below was run locally.

**Built**
- `DEMO_MODE` (requires `MOCK_MODE=true`, no admin e-mail, no open registration in production): guest sessions (`POST /api/v1/demo/session`), per-guest isolation, sample scenarios, reset, automatic expiry and purge (including files and workflow checkpoints), per-address and global hourly sign-up ceilings, an active-guest cap, per-guest caps (complaints, evidence, investigations, upload size). Migration `0007` (`users.is_demo`, `users.demo_expires_at`, `stored_files`).
- `STORAGE_BACKEND=database`: evidence in PostgreSQL, because Render's disk is ephemeral. PostgreSQL checkpoints for the LangGraph workflow, so a run waiting for approval survives a restart.
- Small connection pools and pre-ping for Neon's scale-to-zero; pooled and direct Neon strings both work; `postgres://` is rewritten for psycopg.
- Frontend: `Explore Live Demo`, guided tour whose steps tick from persisted server state, guest banner with reset and expiry, a "waking the server" notice, "skipped/waiting" and duration display on the agent pipeline, `VITE_API_BASE_URL`, `vercel.json` (SPA rewrite, CSP and security headers).
- Deployment: `render.yaml`, `backend/scripts/start.sh` (migrate, then serve on `$PORT`), `.env.demo.example` (variable groups A to F), `.github/workflows/demo.yml`, an optional `demo-keepalive.yml` (off until a repository variable is set), `docs/FREE_DEMO_DEPLOYMENT.md`.
- Checks: `scripts/demo_smoke.py` (HTTP, works against a live URL), `scripts/check_deploy_config.py`, `frontend/scripts/check-bundle.mjs`, Playwright `e2e/demo.spec.ts`.

**Defects found by running the browser journey, and fixed**

| Defect | Fix |
|---|---|
| After approval the "How to file" panel never appeared: the filing agent finishes in the background and the submission was not refetched | `useInvestigation` now refetches the complaint's dependent data when a running/pending investigation turns final (with a regression test; an early version of the fix looped forever and was caught by running it) |
| The investigation page polled `/investigation/events` before any investigation existed, producing a 404 on every first visit | The events query is disabled until the investigation exists |
| "Leave demo" ended on `/login` because the protected-route redirect won the race | A full page load to `/` after clearing the session |
| `/demo` had no reset control (it sits outside the app shell) | The guest banner is shown there too |

**Run, with results:** backend 594 passed / 1 skipped (SQLite); `tests/test_demo.py` 22 passed on PostgreSQL 16; frontend 131 passed; ESLint 0 errors; tsc clean; Playwright demo journey 3/3; `demo_smoke.py` all PASS on PostgreSQL 16 through `start.sh` (about 185 MB resident after a full journey; limit 512 MB); restart with a workflow awaiting approval, then approval to completion; expiry purge emptied users, files, complaints and checkpoints; `check_deploy_config.py` and the bundle scan pass; `actionlint` and `shellcheck` clean.

**Not run:** any real Render, Neon or Vercel deploy; Docker image builds; the new GitHub Actions workflows on a real runner; behaviour behind Render's real proxy headers; Neon cold-start timing; the live-provider suite.

---

## Phase 6: frontend-only live demo (Vercel, no backend)

Goal: a public, interactive demo deployed **only** on Vercel, with no backend, database, key or paid service, that shows the whole product and
the eight-agent architecture honestly. **Nothing has been deployed to Vercel**; everything below was run locally.

**Design.** One seam in `frontend/src/api/client.ts`: when `VITE_DEMO_MODE=true` the transport hands requests to an in-browser engine
(`src/demo/engine.ts`, about 40 endpoints) instead of calling `fetch`, so the existing pages are reused unchanged. The engine answers from
**fixtures recorded from the real backend** (`backend/scripts/record_demo_fixtures.py`: real API, rules, extractors and eight-agent LangGraph on mock providers) and
from progress kept in `localStorage`. Agent progress is a pure function of elapsed time, so durations are scheduled and disclosed. The real backend
integration is untouched and is still the default; a normal build aliases the engine to an empty stub so it cannot ship.

**Built**
- Five fictional scenarios (`backend/app/demo/showcase_scenarios.py`): damaged e-commerce product, refund not received (amount mismatch flagged), defective electronic product, paid service not delivered (supervisor retry), misleading advertisement (order-number mismatch flagged).
- Landing in demo mode: DEMO MODE badge, *Start Interactive Demo* and *Explore Sample Investigation* (a finished run), technology stack, demo-vs-full-app comparison. Banner, demo page, evidence step, investigation page, filing panel and tracker carry the disclosures.
- Wizard: fill from a scenario, *Use sample evidence* (uploaded files are not read), custom complaints matched to the nearest scenario and personalised by text substitution.
- Investigation: SVG workflow graph with dependencies and the approval gate, clickable agents with purpose, status, simulated duration, attempts, findings and structured result.
- Draft edits saved in the session with an amount re-check (an untraceable amount blocks approval); approval; filing preparation; follow-ups; tracker; reset. `submission/simulate` is refused: **no filing confirmation is ever created**.
- `vercel.json` (SPA rewrite, `connect-src 'self'`), `.env.demo.example`, `docs/VERCEL_FRONTEND_DEMO.md`, README rewrite of the demo sections.

**Run, with results:** see the table in [TESTING_GUIDE.md](TESTING_GUIDE.md). Frontend vitest 148 passed (20 files); tsc clean; ESLint 0 errors (4 pre-existing warnings); production build in both modes; bundle scan OK; Playwright
no-backend journey 3/3 with zero API or off-origin requests; backend suite re-run (new files only); `check_deploy_config.py` all checks pass.

**Not run:** an actual Vercel deploy (needs your account); other browsers than Chrome; real mobile devices (a 390 px viewport was tested); screen readers.

**Known limits (stated in the app):** no LangGraph, LLM, search or OCR in the browser; only bundled sample evidence has extraction; a typed complaint is matched to the closest scenario, so its findings are
those of that scenario with the visitor's names and amounts substituted; fixtures contain the 2026-12-22 recording date; on a phone the workflow graph scrolls sideways (the agent list below it is the compact view).

