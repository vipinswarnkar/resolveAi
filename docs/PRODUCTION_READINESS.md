# Production Readiness

**Verdict: not ready for public use.** The application is complete and well tested **in mock mode**. Every external
integration (LLMs, search, OCR, embeddings, Qdrant, email, malware scanning, tracing) is implemented but has **never been run
against the real service**, no container image has ever been built, no CI workflow has run on a real runner, the legal
knowledge base is empty, and nothing has had an independent security, legal or regulatory review. This document separates
what is established from what is merely written.

Last verified: **2026-12-22** (end of the Phase 3 engineering pass), on the final tree, in a sandbox with no provider credentials, no container registry
access and no GitHub Actions runner. "Tested" always names the kind of test; a fake or mocked transport proves the adapter
handles the *documented* request/response shapes, not that the vendor behaves that way today.

## 1. Implemented and tested

Evidence is automated unless it says "manual".

| Area | What is established | Evidence |
|---|---|---|
| Whole product in `MOCK_MODE` | Register, wizard, evidence, eight-agent LangGraph run with pauses for information and approval, drafts, filing guidance, tracking, dashboard | 572 backend tests, 115 frontend tests, 2 Playwright journeys, all green on the final tree (details and exact commands in `TESTING_GUIDE.md`) |
| Database | SQLite and PostgreSQL 16 give the same results; six migrations apply, match the models, and reverse cleanly | Full suite on both (PostgreSQL: 572 passed, 1 skipped); `alembic upgrade head / check / downgrade base / upgrade head` on both |
| Workflow robustness | Retries, graceful degradation, checkpoint resume, one active run per complaint, interrupted-run recovery | `tests/test_workflow.py`; checkpoints on PostgreSQL |
| LangGraph control | Parallel agent branches, conditional routing, interrupt for information and approval, cancel and resume from the last checkpoint, bounded model tool calling for the policy agent, state validation between nodes | `test_workflow`, `test_workflow_control`, `test_tool_calling` |
| RAG and document intelligence | Parsers (PDF, DOCX, HTML, text), chunking, retrieval with optional lexical rerank, evaluation metrics, a source fetcher restricted to `gov.in` / `nic.in` over https that only writes a **draft** manifest a human must verify; document classification, field extraction with confidence, and evidence-to-complaint linking with mismatch warnings | `test_rag*`, `test_document_intel_linking` |
| Session security | Single-use refresh tokens with reuse detection, optional TOTP MFA with recovery codes, hash-chained audit log, PII redaction before provider calls, per-user and global spend caps | `test_sessions`, `test_mfa`, `test_pii`, `test_budget` |
| File storage | Local, S3 (against moto and a fault-injecting fake) and encrypted-at-rest storage behind one interface | `test_storage` |
| Local OCR | Tesseract adapter, including a test that runs the real `tesseract` binary on a generated image | `test_ocr_documents` |
| Operations | Production compose overlay validated structurally; backup and restore round trip against PostgreSQL 16 (including refusal to overwrite and checksum failure paths) | `scripts/test_backup_restore.sh`, `ops.yml` |
| Configuration | `.env*.example` only name real settings; the environment reference is generated from the code; production real mode refuses a non-https or localhost `FRONTEND_BASE_URL` | `test_docs_and_templates`, `test_real_mode` |
| Multi-process run (manual, Stage 2) | API, Celery worker, Redis, PostgreSQL as separate processes: runs execute in the worker, survive restarts of API and worker, a killed worker's run is failed and retryable | Manual run, recorded in `DOCKER_VALIDATION.md`. Not an automated test |
| "No silent fallback" | Real mode with a missing credential is HTTP 503 `provider_not_configured`, never mock output | `tests/test_real_mode.py` and per-provider tests |
| Anti-fabrication controls | Drafts validated against the user's own facts; policy excerpts must appear verbatim in the cited source; legal citations only from ingested documents in real mode; empty knowledge base means no provisions suggested; OCR returns no confidence when there is no text; the LLM does not decide channels, deadlines or eligibility | `test_agents`, `test_search_grounding`, `test_rag`, `test_ocr_documents` (against fakes, see section 2 for the live part) |
| Authentication and sessions | Hashing, token claims, per-account lockout, password change/reset/logout-all revoke sessions, optional HttpOnly refresh cookie with CSRF guard, ownership isolation (other users get 404) | `test_auth`, `test_security` |
| Email flows (logic) | Verification and reset tokens (hashed, single-use, expiring, never logged), rate limits, daily cap, retry, delivery log without bodies, preferences, no mail in mock mode, reminders de-duplicated | `test_email` |
| Security hardening (logic) | Headers and API CSP, request ids, proxy-aware client IP, upload checks and malware-scan policy (including fail-closed), audit log (never raises, drops secret-looking keys), data export, rate-limited, account deletion | `test_security` |
| Observability | Structured JSON logs with redaction; ids on every record; metrics; admin endpoints are admin-only and metadata-only; LangSmith **client** hides content unless told otherwise, checked with the real client against a local capture server | `test_observability`, `tests/support/trace_probe.py` |
| Contracts and generated docs | OpenAPI, TypeScript types and the API/schema reference cannot drift | `gen_reference --check`; regenerate-and-diff run locally |
| Static checks | `ruff` clean; ESLint 0 errors (4 advisory warnings); `tsc` clean; `actionlint` clean on all workflows; `docker compose config` valid | Run on the final tree |
| Dependencies | Python versions are pinned in `requirements.lock`; the full suite passes inside a fresh environment built from it; `npm audit`: 0 issues; `pip-audit`: 1 advisory (below) | Run on the final tree |
| Live-test gating | The paid provider suite is inert by default, skips with named reasons, is manual-only in CI, and contains no credential literals; its OCR fixture was read back correctly by an independent OCR engine | `tests/test_live_suite_gating.py` |

## 2. Implemented but not live-tested

These exist, pass their tests against fakes, and have **never touched the real thing**. Expect first-contact problems.

| Item | Tested against | What could still be wrong |
|---|---|---|
| Claude and Qwen adapters (official `anthropic` / `openai` SDKs) | Fake transport under the real SDK | Real request acceptance (e.g. forced tool call with `thinking` disabled), model names, real retry and `Retry-After` behaviour, token counts, that your configured prices produce sensible cost estimates (no vendor prices are built in; with none set, cost is `None`), structured-output quality on real complaints |
| Tavily (`tavily-python`) and Google Custom Search (`google-api-python-client`) | Fake HTTP adapter under the real SDKs | Response shape drift, quota errors (Google reports exhaustion as HTTP 403), result relevance, whether official sources are returned |
| Google Vision OCR (`google-cloud-vision`, REST transport) | Protobuf response fakes | Real confidence values and layout, per-page cost, behaviour on poor scans or handwriting |
| Embeddings (`openai` SDK) and Qdrant (`qdrant-client`) | Fake transport; the client's in-memory mode | Real endpoint compatibility, server-side Qdrant behaviour (payload indexes are no-ops in local mode), filter performance, **retrieval quality on real legal text** (needs ingestion first and `scripts/eval_retrieval.py`) |
| SMTP and Resend (`resend` SDK) | Fake SMTP object; fake HTTP client under the SDK | Real TLS negotiation, authentication, **actual delivery**, SPF/DKIM/spam placement |
| ClamAV | Fake socket | Real INSTREAM exchange (a live test exists; **detection is not covered**) |
| S3 storage | moto's in-process S3 emulation | Your bucket policy, KMS permissions, region and endpoint behaviour (MinIO / R2 differences) |
| Docker images and the production overlay | `docker compose config` only | **Neither image has ever been built.** Dockerfile correctness, the lock install, health checks, restart behaviour, the nginx proxy |
| nginx CSP and headers | Read only | Never loaded in a browser; a violation could break a page |
| Cookie mode | Unit tests and `TestClient` | Real-browser SameSite/Secure behaviour on your domains, TLS, and cross-origin deployments |
| GitHub workflows | `actionlint` and running the same commands locally | None has run on a real runner. The `docker` workflow is the first thing to exercise the Dockerfiles and may fail |
| Celery beat container, reminders | `beat` ran locally against a temporary Redis; reminder logic is tested | The container, and real scheduled sends |
| LangSmith tracing | Real client, local capture server | The real service, and what your account retains |
| Admin operations page | Component tests and API tests | Use against real traffic; metrics are per process and reset on restart |
| HSTS | API sets it in production (tested); nginx line is commented out | Enabling it correctly behind your TLS |

The opt-in suite in `backend/tests_live` covers Claude, Qwen, both search providers, OCR, embeddings, Qdrant, email and a clean
ClamAV scan. **It has not been run.** Running it is the right first step after supplying credentials (see
`INTEGRATION_GUIDE.md`).

## 3. Requires your credentials or accounts

| Needed for | What to supply |
|---|---|
| LLM (one of) | `ANTHROPIC_API_KEY` + `ANTHROPIC_MODEL`, or `QWEN_API_KEY` + `QWEN_BASE_URL` + `QWEN_MODEL`. Optional price variables for cost estimates |
| Web research (one of) | `TAVILY_API_KEY`, or `GOOGLE_SEARCH_API_KEY` + `GOOGLE_SEARCH_ENGINE_ID` |
| OCR | `OCR_API_KEY` (Google Cloud Vision) |
| RAG | `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL`; a Qdrant instance (`QDRANT_URL`, `QDRANT_API_KEY` if managed). **Use a new `RAG_COLLECTION` name if you change the embedding model** |
| Email | SMTP host, user, password, sender, **or** `RESEND_API_KEY` + `EMAIL_FROM`; a sender domain you control with SPF and DKIM set up |
| Storage (optional) | `S3_BUCKET` and credentials or an instance role, if you do not want local disk |
| OCR alternative | None: `OCR_PROVIDER=tesseract` needs only the image built with `INSTALL_TESSERACT=true` |
| Optional | LangSmith key; a ClamAV daemon (`MALWARE_SCAN=clamav`); `MFA_ENCRYPTION_KEY`, `STORAGE_ENCRYPTION_KEYS` (generate yourself) |
| Live tests in CI | A GitHub Environment `live-providers` holding the secrets and variables the workflow reads |
| Operations | A production secret (`JWT_SECRET_KEY`, 32+ chars), `POSTGRES_PASSWORD`, `ADMIN_EMAILS`, explicit `CORS_ORIGINS`, public https `FRONTEND_BASE_URL`. The full list is in `ENVIRONMENT_VARIABLES.md` and `USER_ACTION_CHECKLIST.md` |

## 4. Requires external authorisation or a decision that is not mine to make

| Item | Why it is outside what the code can settle |
|---|---|
| **Legal knowledge base content** | Real mode retrieves only from documents an operator ingests, and the base **starts empty**. Someone qualified must choose the official sources (Acts, Rules, notices), supply them, and confirm they are current. Nothing generated has been put there, and the 16-entry hand-written table is for mock mode only and is unverified |
| Legal review of what the product says | Disclaimers, limitation-period and jurisdiction wording, the consumer-facing claims, and the draft templates. Figures in the app are indicative heuristics, not legal deadlines |
| Privacy and regulatory assessment | The system stores personal data and sends complaint text and documents to third-party processors in real mode. Whether this meets the data-protection and other laws that apply to **you**, and what notices, consents, processor agreements, retention periods and deletion duties you need, requires a proper assessment. **No compliance is claimed** |
| Independent security review | No threat-model sign-off, penetration test or code audit has been done |
| NCH and e-Jagriti | No public submission API is assumed or used. Filing is user-guided: the user logs in, completes OTP and CAPTCHA, files, and records the reference number. Any automated integration would need permission from the portal operators and must not bypass CAPTCHA or authentication |
| Vendor terms | Whether each provider's terms allow sending users' documents to it, and in which region |
| Deployment | Nothing has been deployed. Creating servers, DNS, TLS certificates and registries, and turning on any workflow that deploys, are your decisions |

## 5. Not implemented (or only partly)

| Gap | Consequence |
|---|---|
| Automated government submission | Intentional. Do not describe the product as filing on the user's behalf |
| Access token in `localStorage` | An XSS flaw would expose it for up to 30 minutes. Cookie mode protects only the refresh token |
| Per-account login lockout is per process | The request rate limiter can be Redis-backed; the failure counter cannot. An attacker can lock a known account for the lock-out period |
| Sign-up bot protection, WebAuthn, device management, enforced MFA for admins | Sign-up is open and challenged only by rate limits and e-mail verification; add a challenge at your edge proxy |
| Application-level database encryption, key rotation procedures | Use volume/database encryption. Only TOTP seeds and (if keyed) uploaded files are encrypted by the app |
| Backup scheduling, off-site copies, S3 and Qdrant backup | The scripts back up PostgreSQL and local files; everything else is yours |
| Email bounce and complaint handling | Addresses that bounce keep being tried (bounded by retries and caps) |
| Distributed metrics, alerting, SLOs, central log shipping | Metrics are per process; logs are JSON on stdout only |
| Hash-pinned dependencies and automatic lock refresh | The lock pins versions, not hashes, and is refreshed by hand |
| Malware **detection** verification, content disarm, a second AV engine | Uploads are unscanned unless ClamAV is configured, and detection is untested live |
| Truncation-proof audit logs | The chain is tamper-evident only if you store its head hash outside the database |
| Hard-delete of complaint evidence on a schedule | Only audit rows and expired tokens have an automatic purge |
| Load and performance testing; manual accessibility audit; browsers beyond Chromium | Unknown capacity; axe-core covers only a subset of accessibility problems |
| PDF export of drafts in Hindi or other non-Latin scripts | The PDF uses built-in Latin-1 fonts, so the export is **refused with an explanation** (text export works) rather than printing question marks. Supporting it needs a bundled Unicode font such as Noto Sans Devanagari, which this repository does not ship |
| Languages other than English in the UI; SMS or push notifications | OCR can read other languages if you install the Tesseract language packs |
| Quality evaluation of retrieval and drafts on real data | Retrieval evaluation exists as a script but has only been run on synthetic fixtures |

## 6. Known advisory

`pillow 13.0.0` CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9 via `reportlab`: no fixed release was listed; the vulnerable function is
never called by this code. It is ignored **by id** in `security.yml`; remove the ignore as soon as a fixed release exists.

## 7. Suggested path to a first real deployment

1. Run the `docker` and `ops` workflows (or `docker compose build` with the production overlay) on a machine that can reach a registry; fix what it finds.
2. Bring the stack up privately in mock mode; load the app in a browser and check the CSP and cookie behaviour.
3. Supply credentials for **one provider at a time**, running `pytest tests_live -k <provider>` first.
4. Ingest the official legal documents you have decided on; run `scripts/eval_retrieval.py`; have a qualified person review answers.
5. Read the output on real (consenting, low-stakes) complaints; watch cost on the operations page.
6. Work through the deployment checklist in `SECURITY.md`; commission the reviews in section 4.
7. Only then consider opening sign-up.
