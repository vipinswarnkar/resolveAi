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
| Frontend | Audit of every page; server-side paging and search; evidence intelligence panel; cancel/resume; axe-core test of 9 screens; code-split admin | 112 Vitest tests, `tsc`, ESLint (0 errors, 4 advisory warnings), build, 2 Playwright journeys |
| Deployment | Production compose overlay (no published data ports, required secrets, one-shot migrate job, dropped capabilities, restart and memory limits); `.env.production.example`; backup and restore scripts with checksums and a no-overwrite rule; `ops.yml`; Tesseract build argument | `docker compose config`, `actionlint`, `shellcheck`, backup → restore round trip on PostgreSQL 16. **No image built** |
| Documentation | README, ARCHITECTURE, AGENT_WORKFLOW, API_DOCUMENTATION, DATABASE_SCHEMA, INTEGRATION_GUIDE, DEPLOYMENT_GUIDE, SECURITY, TESTING_GUIDE, ENVIRONMENT_VARIABLES (generated), PRODUCTION_READINESS, USER_ACTION_CHECKLIST | Generated docs checked in tests; `gen_reference --check` and `gen_env_docs --check` up to date |

## Final verification run (end of Phase 3)

All of these were executed in this environment on the final tree; nothing is carried over from earlier runs.

| Check | Result |
|---|---|
| Backend, SQLite | 570 passed, 1 skipped |
| Backend, PostgreSQL 16 (+ Postgres LangGraph checkpointer) | 570 passed, 1 skipped |
| `ruff check app tests tests_live migrations scripts` | all checks passed |
| `backend/tests_live` without credentials | 13 skipped (collects; opt-in gate works) |
| Frontend `tsc`, ESLint, Vitest, build | clean; 0 errors / 4 warnings; 112 passed; built |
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
