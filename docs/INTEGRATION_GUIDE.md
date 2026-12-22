# Integration Guide

ResolveAI talks to the outside world only through the provider interfaces in `backend/app/integrations/base.py`.
Application code never imports a vendor SDK or URL; `integrations/factory.py` picks an implementation from settings.

## Verification status of each integration

Read this first. "Tested" below means automated tests that run in CI without network access. **No real provider has ever been
called**: every adapter uses the vendor's **official SDK** (so request construction, authentication headers, pagination and
error classes come from the vendor's code, not ours) and is tested by putting a fake transport *under* that SDK.
That proves our code handles the documented response shapes, retries and maps errors correctly; it does not prove your
account, model id, quota or the vendor's current behaviour.

| Provider | Mock (default) | Real adapter (official SDK) | You must supply |
|---|---|---|---|
| LLM | `MockLLMProvider` | `ClaudeProvider` (`anthropic`; forced tool call), `QwenProvider` (`openai` against an OpenAI-compatible endpoint) | `ANTHROPIC_API_KEY` + `ANTHROPIC_MODEL`, or `QWEN_API_KEY` + `QWEN_BASE_URL` + `QWEN_MODEL` |
| Web search | `MockSearchProvider` | `TavilySearchProvider` (`tavily-python`), `GoogleSearchProvider` (`google-api-python-client`, Custom Search JSON API) | `TAVILY_API_KEY`, or `GOOGLE_SEARCH_API_KEY` + `GOOGLE_SEARCH_ENGINE_ID` |
| OCR | `MockOCRProvider` | `RealOCRProvider` (`google-cloud-vision`, REST transport, API key), `TesseractOCRProvider` (`pytesseract` + the local `tesseract` binary) | `OCR_API_KEY`; or nothing but the binary (`OCR_PROVIDER=tesseract`) |
| Embeddings | `MockEmbeddingProvider` | `OpenAICompatibleEmbeddingProvider` (`openai` SDK, `{base}/embeddings`) | `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL` |
| Vector store | in-memory | `QdrantVectorStore` (`qdrant-client`) | `QDRANT_URL` (+ `QDRANT_API_KEY`) |
| Filing | `MockGovernmentProvider` (simulated) | `NCHGuidedSubmissionProvider`, `EJagratiGuidedSubmissionProvider`, `CompanyGuidedProvider` | nothing: these **do not submit anything** (see below) |
| Email | `MockNotificationProvider` (in-memory outbox, never sent) | `ResendNotificationProvider` (`resend` SDK), `SMTPNotificationProvider` (stdlib `smtplib`) | `RESEND_API_KEY` + `EMAIL_FROM`, or `SMTP_*` |
| File storage | local disk | `S3Storage` (`boto3`; MinIO / R2 / B2 through `S3_ENDPOINT_URL`) and an encryption wrapper (Fernet) usable over either | `S3_BUCKET` and credentials / role; `STORAGE_ENCRYPTION_KEYS` |
| Malware scan | off | ClamAV over its INSTREAM socket protocol | a reachable `clamd` |
| Tracing | off | LangSmith client | `LANGSMITH_API_KEY` |

All variables, defaults and meanings: [ENVIRONMENT_VARIABLES.md](ENVIRONMENT_VARIABLES.md). All adapters share
`integrations/real/_sdk.py`: bounded retries with backoff (honouring `Retry-After`), typed errors that never contain URLs, keys
or response bodies, one usage record per logical call, and a timeout on every request.

Before relying on a real adapter, run it once against the real service with a throwaway key and check the output (the
opt-in suite in [Live provider tests](#live-provider-tests-stage-11), see also [TESTING_GUIDE.md](TESTING_GUIDE.md)). Expect to adjust
something on first contact.

## Mock mode and real mode

```
MOCK_MODE=true    # default; every provider is a local deterministic mock; no network; no keys
MOCK_MODE=false   # every provider is real; a missing credential is an error, never a silent fallback
```

In real mode, an unconfigured provider raises `ProviderConfigurationError`, which the API returns as **HTTP 503** with
`{"error": {"code": "provider_not_configured", ...}}`. The investigation is not started with fake data. The frontend shows
the message from the server. Mock output is always marked: `[SIMULATED]` titles, `is_simulated` flags, a visible banner,
and `simulated` verification badges.

Selectors that have only one real implementation (`OCR_PROVIDER=real`, `EMBEDDING_PROVIDER=real`,
`VECTOR_STORE_PROVIDER=qdrant`, `GOV_PROVIDER=guided`) still reject any other value in real mode instead of ignoring it.

## Configuration reference

All settings are environment variables read by `app/core/config.py`. `.env.example` lists them; copy it to `.env`
(never commit `.env`).

| Provider | Selector | Required in real mode |
|---|---|---|
| LLM | `LLM_PROVIDER=claude` or `qwen` | Claude: `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`. Qwen: `QWEN_API_KEY`, `QWEN_BASE_URL`, `QWEN_MODEL` |
| Search | `SEARCH_PROVIDER=tavily` or `google` | Tavily: `TAVILY_API_KEY`. Google: `GOOGLE_SEARCH_API_KEY`, `GOOGLE_SEARCH_ENGINE_ID` |
| OCR | `OCR_PROVIDER=real` | `OCR_API_KEY` |
| Embeddings | `EMBEDDING_PROVIDER=real` | `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL` |
| Vector store | `VECTOR_STORE_PROVIDER=qdrant` | `QDRANT_URL` (and `QDRANT_API_KEY` for a hosted cluster) |
| Filing | `GOV_PROVIDER=guided` | none |
| Email | – | `SMTP_HOST`, `SMTP_FROM` (`SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` as needed) |

Model names are not defaulted on purpose: choose the model you have access to and set it explicitly.

Keys are read on the server only. They are never sent to the frontend, never logged (log redaction masks keys, tokens
and passwords), and `VITE_*` variables are public by design, so never put a secret in one.

## Government portals: what is and is not implemented

* **NCH and e-Jagriti are not integrated.** No public submission API is assumed or called. The "guided" providers
  generate a checklist, the portal URL, step-by-step instructions, a field-by-field copy sheet and a follow-up plan.
* **The user submits on the portal themselves.** Identity verification, OTP and any CAPTCHA are completed by the user.
  The app never automates, bypasses or scripts a login or CAPTCHA.
* The submission record is created as `prepared`. It becomes `submitted` only when the **user** reports that they filed
  it (`POST /complaints/{id}/submission`) and enters the docket or reference number. The tracker then calculates follow-ups from that date.
* In mock mode `POST /complaints/{id}/submission/simulate` produces a clearly labelled **simulated** reference number so
  the whole path can be demonstrated; the endpoint is refused in real mode. A simulated submission is never presented as filed.

If an official API is published later, implement `GovernmentComplaintProvider.prepare` (and a submit method) in
`integrations/real/gov.py`; callers do not change. Keep the explicit-approval gate: the supervisor will not route to
`filing` without `human_approval.approved`.

## Adding a provider

1. **Implement the interface** in `integrations/real/<name>.py`. Validate configuration in `__init__` and raise
   `ProviderConfigurationError` when something is missing. Wrap network and parsing failures in `ProviderError` (`app/core/errors.py`)
   without including secrets in the message. Use timeouts.
2. **Register it** in the matching `get_*` function of `integrations/factory.py`. Unknown names must raise through
   `_unknown(...)` / `_require(...)`, never fall back.
3. **Add a setting** to `Settings` and to `.env.example`.
4. **Test** the configuration error in `tests/test_real_mode.py` and any pure parsing logic with recorded sample
   payloads. Do not make CI depend on the live service.
5. For LLM providers: `complete_structured(*, task, system, prompt, schema, context=None)` must return an instance of
   the Pydantic `schema`. The shared `_extract_json` helper and one repair retry are in `real/llm.py`; reuse them.

### Interfaces

| Interface | Methods |
|---|---|
| `LLMProvider` | `complete_structured(*, task, system, prompt, schema, context=None)` |
| `SearchProvider` | `search(query, *, company=None, max_results=5)` → `SearchResult[]` |
| `OCRProvider` | `extract_text(data, mime_type, filename, hints)` → `OCRResult` |
| `EmbeddingProvider` | `embed(texts)` → vectors |
| `VectorStore` | `upsert(collection, items)` with items `(id, vector, payload)`; `query(collection, vector, *, top_k=5, filters=None)` → `VectorHit[]` |
| `GovernmentComplaintProvider` | `prepare(package)` → `SubmissionPreparation`; `simulate_submit` (mock only) |
| `NotificationProvider` | `send(to_email, subject, body)` |

## Test hooks

`factory.set_override(kind, instance)` and `factory.clear_overrides()` replace a provider for the duration of a test,
for example to inject a "rogue" LLM that tries to change the routing decision or an LLM that fails twice to exercise
retries. They are not used by application code.

## Where each provider is used

| Provider | Used by |
|---|---|
| LLM | Intake, Evidence, Policy, Rights, Eligibility (explanation only), Drafting (narrative), and the Supervisor's optional review note (never routing or validation). Not Filing. |
| Search | Policy research |
| OCR | Evidence upload processing for images and scanned PDFs (text PDFs are read directly with PyMuPDF) |
| Embeddings + vector store | The consumer-rights knowledge base lookup in the Rights agent |
| Gov providers | Filing and tracking agent |
| Notifier | Verification and password-reset emails, approval-ready, completion, approval-reminder, follow-up-due and status-update emails |

## LLM providers (Stage 3)

**What is tested:** both adapters run the real vendor SDKs over a fake `httpx` transport, so the request body, headers,
retry behaviour and error mapping are exercised, but no request has reached Anthropic or a Qwen endpoint.

| Behaviour | How it works |
|---|---|
| Structured output | Claude: forced tool call `submit_result` whose `input_schema` is the Pydantic JSON schema. Qwen: `response_format=json_object` (switch off with `QWEN_JSON_MODE=false`) plus the schema in the prompt. Output is always validated with Pydantic. |
| Invalid output | One repair re-prompt that names the validation errors; then `ProviderOutputError`. |
| Truncation | `stop_reason=max_tokens` / `finish_reason=length` raises `ProviderOutputError` that names `LLM_MAX_TOKENS`. It is never parsed or re-prompted. |
| Retries / rate limits | SDK retries 429, 5xx, 529 and connection errors up to `LLM_MAX_RETRIES`, honouring Retry-After. Exhaustion becomes `ProviderRateLimitError` (503 `provider_rate_limited`) or `ProviderError`. |
| Fail-fast errors | 400/401/403/404 raise `ProviderBadRequestError` / `ProviderAuthError` with `retryable=False`; the workflow does not re-run the agent. |
| Timeouts | `LLM_TIMEOUT_SECONDS` -> `ProviderTimeoutError`. |
| Usage and cost | Every call is recorded (`app/integrations/usage.py`) and summed per agent execution (`llm_provider`, `llm_model`, `llm_calls`, `input_tokens`, `output_tokens`, `cost_usd`), including failed attempts. Cost is `null` unless **both** `LLM_PRICE_*` values are set; mock calls report 0 tokens and no cost. |
| Logging | One structured `provider_call` line per call (no prompt text, no keys). The `anthropic`/`openai`/`httpx` loggers are pinned to WARNING because they print request bodies at DEBUG. |
| Sampling | `LLM_TEMPERATURE` applies to Qwen only. `messages.create()` in the installed `anthropic` SDK has no temperature parameter. |

**Where the LLM is used.** Intake, Evidence, Policy, Rights, Drafting and the Eligibility *explanation* write prose
from structured inputs. Deadlines, channel and eligibility come from the deterministic rules engine, and the draft
validator rejects amounts, dates and legal references that are not in the user's records or retrieved findings.

**Supervisor.** Routing and validation remain deterministic. After validation the Supervisor asks the LLM for a short
review note (`validation_result.briefing`, `briefing_source` = `llm` or `deterministic`). It runs after the result is
final and cannot change `passed`, issues or routing. Its text is rejected, and a note built only from the validation
issues is used, if it contains an amount not in the user's records, a section/rule not among the retrieved findings,
or an outcome promise. Any provider failure also falls back. The note is exposed in `final_result.validation` while
the run awaits approval and after completion.

**First things to check on a live run** (unknown until credentials exist):
1. Does the Anthropic API accept `thinking: {"type": "disabled"}` together with a forced `tool_choice`? If not, set `ANTHROPIC_DISABLE_THINKING=false`.
2. Does your Qwen/DashScope endpoint accept `response_format=json_object`? If not, set `QWEN_JSON_MODE=false`.
3. Do the model ids you set in `ANTHROPIC_MODEL` / `QWEN_MODEL` exist for your key?

## Web search and policy research (Stage 4)

**Status:** the Tavily adapter uses `tavily-python` and the Google adapter uses `google-api-python-client`'s Custom Search
service (static discovery document, so no discovery request is made). Both are tested **only against a fake HTTP adapter under the
real SDKs** (request shape, parsing, retries, typed errors, no key leakage). **Live verification is pending: no
search credentials have been used.** Tavily's response fields (`results[].url/title/content/score/published_date`) and
Google's (`items[].link/title/snippet`) are taken from the providers' documented shapes and have not been confirmed
against a live call.

| Concern | Behaviour |
|---|---|
| Error handling | 429/5xx/timeouts retry up to `SEARCH_MAX_RETRIES` honouring Retry-After (capped at 10 s). 401/403 -> `ProviderAuthError`, 400/404/422 -> `ProviderBadRequestError` (no retry). Google's quota 403 is reported as a rate limit. Messages never contain the request URL, key or response body. |
| Nothing invented | A result without a URL is dropped. Titles, dates and excerpts are exactly what the provider returned. Google returns no relevance score, so a rank-derived value is used (documented here, not presented as a provider score). |
| Source classes | `official` (government `gov.in`/`nic.in` or `SEARCH_OFFICIAL_DOMAINS`), `company_site` (host's registrable name is exactly the company's name or its first word, a **heuristic**: a look-alike domain with extra words does not match, but a squatted exact name would), `secondary` (everything else), `simulated` (mock). |
| Ranking | official, then company site, then `SEARCH_PREFERRED_DOMAINS`, then relevance. `SEARCH_BLOCKED_DOMAINS` are excluded from the request (Tavily `exclude_domains`, Google `-site:`) and again after retrieval. |
| Finding fields | `title`, `source.url`, `source.source_class`, `source.retrieved_at`, `source.published`, `source.excerpt`, `source.confidence` (relevance), `source.verification_status`. |
| Grounding | The URL always comes from the retrieved result by index, never from the model. The quoted clause must appear verbatim in the retrieved text, otherwise the snippet is shown instead and the note says so. |
| `verified_source` means | quote found verbatim in a retrieved page from an official or company-site domain, and the page is not older than `SEARCH_MAX_AGE_DAYS`. It does not mean the page is current law or that the policy applied to your purchase. Secondary sources and unmatched quotes are `needs_verification`. |
| Outdated / undated | Old pages are flagged in `conflicts_or_outdated`; a missing or unreadable date adds a note and is never assumed recent. |
| Failures | Some searches failing -> reported in `warnings`. **All** failing -> the agent raises and is shown as degraded; it does not fall back to mock data. No results -> an explicit "no policy documents found" finding list, never filler. |

Tests: `backend/tests/test_search_grounding.py`.

## Legal knowledge base: RAG with Qdrant (Stage 5)

**Status:** ingestion, parsing (PDF, DOCX, HTML, text), chunking, retrieval, optional reranking, filters, citation checks,
evaluation, the embedding adapter and the Qdrant adapter are implemented and tested with a deterministic test embedding, the
`qdrant-client` in-memory mode and a **fictional** test corpus. **Not verified:** a real Qdrant server, a real embedding model, and retrieval quality on
real legal documents. **The repository contains no legal text and the knowledge base is empty until an operator
ingests documents.**

| Concern | Behaviour |
|---|---|
| Source of truth | Documents the operator supplies in `knowledge/` with a manifest (`source_url`, `document_type`, `jurisdiction`, `authority`, `publication_date`, `last_verified_date`, `verified_by`, `categories`). Nothing is generated or summarised into the index. |
| Real mode vs mock mode | `MOCK_MODE=false`: the Rights agent retrieves only from the ingested collection. If it is empty the agent suggests **no** provisions and says why. The 16-entry hand-written table is used **only** in mock mode and is labelled unverified. |
| Chunking | Paragraph-packed, up to `RAG_CHUNK_CHARS`, with `RAG_CHUNK_OVERLAP`. A new heading (`Section 5`, `Rule 4`, `Regulation 3`, `Article 12`, numbered clauses) always starts a new chunk. `section_ref` is set only if the heading text literally appears; `page` comes from the PDF page. |
| Metadata on every chunk | title, instrument, source URL, publication date, last verified date, verified by, document type, jurisdiction, authority, categories, ecommerce flag, section reference, page. A point missing provenance is never returned. |
| Filters | jurisdiction (`RAG_JURISDICTION`), complaint category (plus `all`), e-commerce-only documents excluded for non-e-commerce complaints, optional document type and authority. Applied in Qdrant (keyword payload indexes created with the collection). |
| Citations | The LLM may select only retrieved chunk ids; others are dropped. The finding's `excerpt` is the stored chunk text verbatim, with source URL, section and page. `check_citations` validates `[n]` markers against the retrieved set. |
| `verified_source` means | the document's `authority` is `official` and `last_verified_date` is within `RAG_MAX_VERIFICATION_AGE_DAYS`. It records provenance, not legal correctness or that the provision applies. |
| Embedding model change | The collection's vector size is compared on every upsert/query and a mismatch is refused: re-ingest into a new `RAG_COLLECTION`. |
| Evaluation | `python scripts/eval_retrieval.py knowledge/eval.json` reports hit@k and MRR for a labelled question set you write. |

**Reranking.** `RAG_RERANK=lexical` reorders the retrieved pool (`pool_factor` × `RAG_TOP_K`) by fusing the vector rank with a BM25
rank (weighted reciprocal-rank fusion, `RAG_RERANK_WEIGHT`). It only reorders candidates that already passed the filters; the
reported similarity stays the vector score. Compare settings with `scripts/eval_retrieval.py --compare`.

**Fetching sources.** `scripts/fetch_sources.py ../knowledge/sources.json --out ../knowledge/files` downloads documents **you list** (see `knowledge/sources.example.json` at the repo root),
only from `gov.in` / `nic.in` over https, re-checking every redirect, with content-type and size caps and a SHA-256 per file.
It writes `fetch_report.json` and a **draft** `manifest.draft.json` whose `last_verified_date` and `verified_by` are left empty: a
person must read each document, confirm it is the current official text, and fill those in before ingesting. The sandbox the code
was written in could not reach these sites, so it has only been tested against fakes. The exact source requirements (instrument
names only; no invented text or section numbers) are in `knowledge/README.md`.

Operator steps are in `knowledge/README.md`.

## OCR and document intelligence (Stage 6)

**Status:** the Google Cloud Vision adapter uses `google-cloud-vision` (REST transport, API-key authentication) and is tested
**only with protobuf response fakes**; it **has not been confirmed with a live call (pending credentials)**. The Tesseract adapter
(`OCR_PROVIDER=tesseract`) is tested with the **real `tesseract` binary** on generated images; it needs the binary and the
language packs in `TESSERACT_LANG` (build the image with `INSTALL_TESSERACT=true`), and raises a configuration error naming what is missing. PDF
text-layer extraction (PyMuPDF), page tracking, classification and field extraction run for real in the tests.

| Concern | Behaviour |
|---|---|
| Confidence | Mean of the engine's per-word confidences. If the engine returns none, `confidence` is `null` and the file is flagged "OCR reported no confidence". The earlier hard-coded 0.8 is gone. Mock OCR output is labelled simulated. |
| Low confidence | Mean below `OCR_LOW_CONFIDENCE` sets `meta.low_confidence`, adds a warning, and marks every extracted field `needs_review`. Per-page confidences are in `meta.page_info`. |
| PDFs | Decided **per page**: a page with a text layer is read directly; a page without one is OCR'd. Mixed PDFs are `pdf_mixed`. Each page's character range is in `meta.page_spans`. |
| Limits are visible | Only the first `OCR_MAX_PAGES` text-less pages are OCR'd; the rest are listed in a warning and `meta.incomplete=true`. A failed page (retryable provider error) is also listed. Bad credentials fail the whole file instead of producing partial text. Text cut at the size cap is reported. |
| No priming | Complaint details are never sent to the OCR service (the mock uses them to fabricate demo text; the real adapter ignores them). The API key is sent in a header, never in the URL. |
| Classification | Deterministic keyword signals: invoice, receipt, warranty, order confirmation, payment record, email, other. Ties and weak signals are reported as such, and a mismatch with the user's category produces a warning and never changes the category. |
| Fields | seller, labelled total, invoice number, order id, GSTIN, document date, warranty period, email headers. Each has `value`, `page`, `source_text`, `needs_review`. A total is taken only from a labelled line; other amounts are listed separately and never promoted. Fields not found are listed in `missing`: nothing is defaulted or filled from the complaint. |
| Large files | PDFs over `EXTRACTION_ASYNC_MIN_PAGES` pages or files over `EXTRACTION_ASYNC_MIN_BYTES` are stored, shown as `processing`, and read by the task runner (`inline`, `background` thread or Celery task `resolveai.extract_evidence`). The UI polls while any file is processing. Jobs lost to a crash are marked failed at the next start (all of them for in-process runners; only stale ones for Celery) so the user can press Reprocess. A Celery enqueue failure marks the file failed and returns 502. |

**Document types and linking.** Classified and extracted: invoices, receipts, warranty documents, order confirmations, payment
records, e-mail exports (`.eml`, `.html`), scanned PDFs and images. Every field carries a confidence (pattern strength combined
with OCR confidence; capped at 0.5 when the OCR engine gave none) and its source text and page. After extraction the fields are
**linked to the complaint's own facts** (amount, company, dates, order and invoice references): agreements and mismatches are shown
in the evidence details and a mismatch becomes a warning; the complaint is never changed automatically.

Where to read the results: `GET /evidence/{id}` -> `meta` (`method`, `pages_total`, `pages_read`, `confidence`,
`warnings`, `intel`). Not implemented: handwriting-specific handling, table extraction, receipts in languages the OCR
engine does not support, and feeding `intel` fields into the Evidence agent (it still re-extracts with its own regexes).

## Email and notifications (Stage 7)

**Modes.** `MOCK_MODE=true` sends nothing: the mock provider only appends to an in-process outbox that is never exposed
by the API, and logs contain neither the address nor the body. The single exception is `NOTIFY_IN_MOCK_MODE=true`
together with a **loopback** `SMTP_HOST` (`localhost`, `127.0.0.1`, `::1`), meant for a local Mailpit/MailHog. A
non-loopback host with that flag is ignored. With `MOCK_MODE=false`, `NOTIFY_PROVIDER` selects `smtp` or `resend`; missing
credentials raise a configuration error (HTTP 503) and there is no fallback to the mock.

**SMTP.** `SMTP_SECURITY=starttls|ssl|none`. `none` combined with `SMTP_USER` is refused so credentials never cross the
network in clear text. Header injection (CR/LF in subject or address) is rejected. Authentication failures and permanent
5xx replies are not retried; 4xx replies and connection errors are.

**Resend.** The official `resend` SDK (its global API key and HTTP client are set per send, and the client is an `httpx`
wrapper so we control timeouts). One idempotency key is generated per logical send and reused on every retry, so a retried
request cannot deliver twice. Not verified against the live service.

**Flows** (all under `/api/v1/auth`):

| Endpoint | Behaviour |
|---|---|
| `POST /forgot-password` | 202 with the same message whether or not the address exists. Rate limited per recipient. |
| `POST /reset-password` | Consumes a single-use token (30 min default), sets the new password, sends a "password changed" notice. |
| `POST /verify-email/request` | Signed in. Sends a new link (24 h default). |
| `POST /verify-email` | Consumes the token and sets `email_verified_at`. |

**Tokens.** 256-bit random, stored only as a SHA-256 hash, single use, purpose-bound (a verification token cannot reset a
password), expiring. The token is generated by the delivery worker at send time, so it is never put on the task queue or
in the database in clear text, and it is never logged. Links use the URL **fragment** (`/reset-password#token=...`); the
frontend reads it and removes it from the address bar.

**Which emails go where.** Verification, reset and password-changed notices are *security* emails: they ignore
notification preferences. All other emails (approval ready, investigation completed, approval reminder, follow-up due,
status update) require a verified address and respect the `email_updates` preference (`follow_up_reminders` for the
reminders). Every email has a `dedupe_key`, so retries and repeated triggers cannot double-send.

**Limits.** `EMAIL_RATE_PER_HOUR` security emails per recipient per hour and `EMAIL_DAILY_CAP` emails per recipient per
24 h. A limited request is logged as `rate_limited` and no message is sent.

**Delivery log.** `email_deliveries` records template, masked recipient (`a***@example.com`), a hash of the recipient,
status, attempts, error *type* and a non-secret context. It never stores the body, tokens or the full address.
Retries use backoff of 30 s, 2 min, 8 min, ... capped at one hour, up to `EMAIL_MAX_ATTEMPTS`.

**Async delivery.** Delivery runs through `notifications.service.dispatch`: inline (tests), a background executor
(`TASK_RUNNER=background`) or Celery (`resolveai.deliver_email`, retrying with a countdown). If the queue cannot be
reached the row is marked `failed` with `queue_unavailable` rather than silently dropped.

**Reminders.** Approval reminders (after `APPROVAL_REMINDER_HOURS` without a decision) and follow-ups that are due are
sent by `resolveai.send_reminders`, scheduled hourly through the Celery beat schedule, or by running
`python scripts/send_reminders.py` from cron. **Reminders do not run unless beat or cron is configured.**

**Known limits.** Resetting a password does not yet revoke JWTs that were already issued (Stage 8). Deliverability
(SPF, DKIM, DMARC, sender reputation) is a DNS and provider matter that this repository cannot verify.

## Live provider tests (Stage 11)

`backend/tests_live/` is a separate, **opt-in** suite that calls the real services. It exists so that the first contact
with each vendor happens in a controlled, tiny test rather than in front of a user. **It has never been run**: no
credentials were available during development. Until someone runs it with real keys, every statement in this guide that
says "live verification pending" still holds.

**Safety properties (tested in the ordinary suite, `tests/test_live_suite_gating.py`):**

- Not collected by a plain `pytest` (`testpaths = ["tests"]`) and not run by any push, pull-request or scheduled workflow.
- Every test skips unless `RESOLVEAI_LIVE_TESTS=1` **and** that provider's own variables are set; the skip reason names what is missing.
- Credentials are read from the environment only; no literal key appears in the suite.
- The only workflow that runs it, `live-providers.yml`, is `workflow_dispatch`-only, uses the `live-providers` GitHub Environment
  (add required reviewers there if you want an approval step) and fails if nothing passed, so an all-skipped run is not a green tick.

**Running it:**

```bash
cd backend
export RESOLVEAI_LIVE_TESTS=1
export ANTHROPIC_API_KEY=... ANTHROPIC_MODEL=...          # add only the providers you want to test
pytest tests_live -v -rs                                  # -k claude | qwen | tavily | google | ocr | embeddings | qdrant | email | clamav
```

| Provider | Variables needed | What it checks | What it does **not** show |
|---|---|---|---|
| Claude, Qwen | key, model (Qwen: also base URL) | A structured call returns a schema-valid object; token counts come from the provider; a deliberately truncated answer **raises** instead of being parsed | Quality on real complaints; behaviour under rate limits; the price table |
| Tavily, Google | key (Google: also engine id) | Results have real http(s) URLs, titles, retrieval time, a source class, none simulated | Relevance, freshness, that an official source is returned (reported, not asserted) |
| Embeddings | key, base URL, model | Stable dimension; a paraphrase is closer than unrelated text | Retrieval quality on legal text (use `scripts/eval_retrieval.py` after ingesting) |
| Qdrant | `QDRANT_URL` set explicitly (a **disposable** instance) | Create, upsert, filtered query never leaks another jurisdiction, count, delete by document, dimension-mismatch refusal; the throwaway collection is removed | Version compatibility beyond the one tested, auth with `QDRANT_API_KEY`, performance |
| OCR | `OCR_API_KEY` | A generated image with known words is read; a blank image returns **empty text and no confidence** | Handwriting, poor scans, multi-page PDFs |
| Email | SMTP or Resend settings and `LIVE_TEST_EMAIL_TO` (a mailbox you own) | The provider **accepts** one message | **Delivery**: inbox placement, SPF/DKIM and spam filtering must be checked by looking at the mailbox |
| ClamAV | `CLAMAV_HOST` (and optionally `CLAMAV_PORT`) | A clean file is reported clean through the real INSTREAM protocol | **Detection is not covered** (skipped test): it needs the EICAR test signature, deliberately not embedded here |

Not in the suite: LangSmith tracing, the full investigation with real providers, any government portal (filing stays
user-guided; no portal API is assumed), and any load, cost or quota test. A passing run is the *start* of verification, not
its end: also try real complaints, read the output yourself, and watch the usage and cost on the operations page.
