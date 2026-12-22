# Environment variables

> Generated from `backend/app/core/config.py` by `python backend/scripts/gen_env_docs.py` (CI fails if it is stale). Do not
> edit by hand: change the comment next to the setting in `config.py` instead.

Every setting is read from the process environment or from a `.env` file (`.env.example` is the development template,
`.env.production.example` the production one). Names are the upper-case form of the field name. Booleans accept
`true/false/1/0`. **Nothing in this list is a default secret**: the only built-in secret-like default is the development JWT key,
which the application refuses to start with when `APP_ENV=production`.

## What you must supply for real mode (`MOCK_MODE=false`)

Real mode never falls back to a mock: a missing key for a selected provider stops start-up (or the first call) with a
`ProviderConfigurationError` that names the variable.

| To use | Select with | You must supply |
|---|---|---|
| Claude (LLM) | `LLM_PROVIDER=claude` | `ANTHROPIC_API_KEY` (+ `ANTHROPIC_MODEL` if you do not want the default) |
| Qwen / any OpenAI-compatible LLM | `LLM_PROVIDER=qwen` | `QWEN_API_KEY`, `QWEN_BASE_URL`, `QWEN_MODEL` |
| Tavily search | `SEARCH_PROVIDER=tavily` | `TAVILY_API_KEY` |
| Google Programmable Search | `SEARCH_PROVIDER=google` | `GOOGLE_SEARCH_API_KEY`, `GOOGLE_SEARCH_ENGINE_ID` |
| Embeddings (RAG) | `EMBEDDING_PROVIDER=real` | `EMBEDDING_API_KEY`, `EMBEDDING_BASE_URL`, `EMBEDDING_MODEL` |
| Qdrant (RAG vector store) | `VECTOR_STORE_PROVIDER=qdrant` | `QDRANT_URL` (+ `QDRANT_API_KEY` if the server requires one) |
| Google Vision OCR | `OCR_PROVIDER=real` | `OCR_API_KEY` |
| Tesseract OCR (local) | `OCR_PROVIDER=tesseract` | the `tesseract` binary (build the image with `INSTALL_TESSERACT=true`); no key |
| Resend email | `NOTIFY_PROVIDER=resend` | `RESEND_API_KEY`, `EMAIL_FROM` |
| SMTP email | `NOTIFY_PROVIDER=smtp` | `SMTP_HOST`, `SMTP_FROM` (+ `SMTP_USER`/`SMTP_PASSWORD` over `starttls`/`ssl`) |
| S3 file storage | `STORAGE_BACKEND=s3` | `S3_BUCKET` (+ region/credentials, or an instance role) |
| LangSmith tracing | `LANGSMITH_TRACING=true` | `LANGSMITH_API_KEY` |


## Core

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `APP_ENV` | `str` | `'development'` | `development` or `production`. Production enforces a strong `JWT_SECRET_KEY`, explicit `CORS_ORIGINS`, Secure cookies and hides `/docs` |
| `MOCK_MODE` | `bool` | `True` | `true`: every provider is a labelled simulation, nothing leaves the process. `false`: real providers; a missing key is an error, never a fallback |
| `LOG_LEVEL` | `str` | `'INFO'` | Python log level |
| `LOG_FORMAT` | `str` | `'text'` | text \| json (json recommended in containers) |
| `API_V1_PREFIX` | `str` | `'/api/v1'` | URL prefix of the versioned API |
| `CORS_ORIGINS` | `str` | `'http://localhost:5173,http://localhost:3000'` | comma-separated browser origins allowed to call the API (no `*` in production) |

## Database

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `DATABASE_URL` | `str` | `'sqlite:///./resolveai.db'` | postgres:// and postgresql:// (as Neon and Render print them) are accepted and rewritten for psycopg 3 |
| `DB_POOL_SIZE` | `int` | `3` | connections kept open per process (PostgreSQL). Free tiers allow few: keep this small |
| `DB_MAX_OVERFLOW` | `int` | `2` | extra connections allowed under load |
| `DB_POOL_RECYCLE_SECONDS` | `int` | `240` | replace connections older than this (serverless Postgres closes idle ones after ~5 minutes) |
| `DB_CONNECT_TIMEOUT_SECONDS` | `int` | `20` | fail a connection attempt after this long (a suspended Neon database needs a few seconds to wake) |
| `CHECKPOINT_POOL_MAX` | `int` | `3` | LangGraph checkpoint connections (PostgreSQL checkpoints only) |

## Auth

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `JWT_SECRET_KEY` | `str` | (set by you) | HMAC key for access and refresh tokens (32+ random characters in production; the dev default is refused there) |
| `JWT_ALGORITHM` | `str` | `'HS256'` | HMAC algorithm: HS256, HS384 or HS512 |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `int` | `30` | lifetime of an access token |
| `REFRESH_REUSE_LEEWAY_SECONDS` | `int` | `10` | a just-used refresh token may be replayed this long (two tabs racing) |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `int` | `7` | lifetime of a refresh token (single-use, rotated on every refresh) |

## Observability

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `ADMIN_EMAILS` | `str` | `''` | comma-separated; those accounts see /admin (verified email required in production) |
| `LANGSMITH_TRACING` | `bool` | `False` | optional LangSmith tracing of the LangGraph workflow |
| `LANGSMITH_API_KEY` | `str` | `''` | LangSmith key (only used when `LANGSMITH_TRACING=true`) |
| `LANGSMITH_PROJECT` | `str` | `'resolveai'` | LangSmith project name |
| `LANGSMITH_ENDPOINT` | `str` | `''` | LangSmith endpoint override (empty = the SDK default) |
| `TRACING_INCLUDE_CONTENT` | `bool` | `False` | False: inputs and outputs are hidden from traces (only ids, timings, names) |

## Hardening

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `TRUSTED_PROXY_HOPS` | `int` | `0` | number of reverse proxies in front; 0 = never trust X-Forwarded-For |
| `DOCS_ENABLED` | `bool | None` | `None` | None = on outside production, off in production |
| `LOGIN_MAX_FAILURES` | `int` | `10` | failed sign-ins per account before a temporary block (in-process counter) |
| `LOGIN_LOCKOUT_MINUTES` | `int` | `15` | how long an account is blocked after `LOGIN_MAX_FAILURES` failures |
| `EXPORT_RATE_PER_HOUR` | `int` | `5` | personal-data exports one user may request per hour |
| `AUDIT_RETENTION_DAYS` | `int` | `365` | audit events older than this are purged by the maintenance task (the hash chain restarts at the oldest kept row) |
| `AUTH_REFRESH_COOKIE` | `bool` | `False` | opt-in: carry the refresh token in an HttpOnly cookie instead of the JSON body |
| `COOKIE_SECURE` | `bool | None` | `None` | None = Secure in production only |
| `MALWARE_SCAN` | `str` | `'off'` | off \| clamav |
| `CLAMAV_HOST` | `str` | `'localhost'` | ClamAV daemon host (only when `MALWARE_SCAN=clamav`) |
| `CLAMAV_PORT` | `int` | `3310` | ClamAV daemon port |
| `CLAMAV_TIMEOUT_S` | `float` | `10.0` | seconds to wait for a scan |
| `MALWARE_SCAN_FAIL_CLOSED` | `bool` | `True` | scanner unreachable => reject the upload (only when malware_scan != off) |

## Uploads

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `STORAGE_DIR` | `str` | `'./storage'` | local backend root; also holds the SQLite checkpoint file by default |
| `MAX_UPLOAD_MB` | `int` | `10` | largest evidence upload accepted, in MB |

## Public demo

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `DEMO_MODE` | `bool` | `False` | true: enables guest sessions (POST /demo/session) and the guided demo in the UI |
| `DEMO_ALLOW_REGISTRATION` | `bool` | `False` | in demo mode open sign-up is closed (so no real consumer data is collected) unless this is true |
| `DEMO_SESSION_TTL_HOURS` | `int` | `6` | guest accounts, with all their data and files, are deleted after this long |
| `DEMO_MAX_ACTIVE_SESSIONS` | `int` | `300` | new guest sessions are refused (503) while this many exist |
| `DEMO_SESSIONS_PER_IP_PER_HOUR` | `int` | `30` | guest sessions one client address may start per hour |
| `DEMO_SESSIONS_PER_HOUR_TOTAL` | `int` | `200` | guest sessions all visitors together may start per hour (a ceiling that holds even if client addresses cannot be told apart behind a proxy) |
| `DEMO_RESETS_PER_HOUR` | `int` | `12` | "reset demo data" presses allowed per guest per hour |
| `DEMO_MAX_COMPLAINTS` | `int` | `6` | complaints one guest may hold |
| `DEMO_MAX_EVIDENCE_PER_COMPLAINT` | `int` | `5` | evidence files one guest may attach to a complaint |
| `DEMO_MAX_UPLOAD_KB` | `int` | `1024` | per-file size limit for guests (the global MAX_UPLOAD_MB still applies) |
| `DEMO_MAX_INVESTIGATIONS` | `int` | `12` | investigations one guest may start (each guest is deleted after the TTL) |

## Spending caps (0 = off)

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `BUDGET_USER_DAILY_INVESTIGATIONS` | `int` | `25` | investigations one user may start per 24 h (0 = unlimited) |
| `BUDGET_USER_DAILY_DRAFTS` | `int` | `60` | drafts one user may generate per 24 h (0 = unlimited) |
| `BUDGET_USER_DAILY_COST_USD` | `float` | `0.0` | estimated LLM spend one user may cause per 24 h (needs `LLM_PRICE_*`; 0 = off) |
| `BUDGET_USER_DAILY_TOKENS` | `int` | `0` | LLM tokens one user may use per 24 h (0 = off) |
| `BUDGET_GLOBAL_DAILY_COST_USD` | `float` | `0.0` | estimated LLM spend for all users per 24 h; new work is refused above it (0 = off) |
| `BUDGET_GLOBAL_DAILY_TOKENS` | `int` | `0` | LLM tokens for all users per 24 h (0 = off) |
| `BUDGET_INVESTIGATION_COST_USD` | `float` | `0.0` | a running investigation is stopped when its own estimated cost passes this (0 = off) |
| `BUDGET_INVESTIGATION_TOKENS` | `int` | `0` | a running investigation is stopped when its tokens pass this (0 = off) |
| `MFA_ENCRYPTION_KEY` | `str` | `''` | Fernet key(s) for TOTP seeds; empty = derived from JWT_SECRET_KEY (see core/secrets_box.py) |
| `MFA_ISSUER` | `str` | `'ResolveAI'` | name shown in authenticator apps |
| `PII_REDACTION` | `bool` | `True` | strip Aadhaar/PAN/cards/OTPs/etc. from text sent to real LLM, search and embedding providers |
| `STORAGE_BACKEND` | `str` | `'local'` | local \| s3 \| database (file bytes in PostgreSQL: for hosts with an ephemeral disk, small files only) |
| `DATABASE_STORAGE_MAX_MB` | `int` | `40` | STORAGE_BACKEND=database: refuse new files once the stored total passes this (Neon free allows 500 MB overall) |
| `STORAGE_ENCRYPTION_KEYS` | `str` | `''` | comma-separated Fernet keys; first encrypts, all decrypt (empty = off) |
| `S3_BUCKET` | `str` | `''` | bucket for `STORAGE_BACKEND=s3` |
| `S3_PREFIX` | `str` | `''` | key prefix inside the bucket |
| `S3_REGION` | `str` | `''` | bucket region |
| `S3_ENDPOINT_URL` | `str` | `''` | for MinIO / R2 / B2 (empty = AWS) |
| `S3_ACCESS_KEY_ID` | `str` | `''` | empty = boto3's standard credential chain (IAM role etc.) |
| `S3_SECRET_ACCESS_KEY` | `str` | `''` | secret for `S3_ACCESS_KEY_ID` (empty = boto3's credential chain) |
| `S3_SSE` | `str` | `'AES256'` | AES256 \| aws:kms \| "" (none; not recommended) |
| `S3_KMS_KEY_ID` | `str` | `''` | KMS key id when `S3_SSE=aws:kms` |
| `S3_ADDRESSING_STYLE` | `str` | `'auto'` | auto \| path \| virtual |

## Workflow

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `TASK_RUNNER` | `str` | `'background'` | background \| inline \| celery |
| `REDIS_URL` | `str` | `'redis://localhost:6379/0'` | Redis for the Celery broker and the shared rate limiter |
| `CHECKPOINT_BACKEND` | `str` | `'sqlite'` | sqlite \| memory \| postgres |
| `CHECKPOINT_SQLITE_PATH` | `str` | `'./storage/checkpoints.sqlite'` | file for LangGraph checkpoints when `CHECKPOINT_BACKEND=sqlite` |

## Celery workers

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `CELERY_STALE_RUN_SECONDS` | `int` | `900` | a running investigation with no activity for this long is failed so it can be resumed |

## Rate limiting

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `RATE_LIMIT_BACKEND` | `str` | `'auto'` | auto \| memory \| redis (see core/rate_limit.py) |
| `RATE_LIMIT_PER_MINUTE` | `int` | `30` | requests per minute per client on rate-limited public endpoints |

## Provider selection (real mode)

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `LLM_PROVIDER` | `str` | `'claude'` | `claude` or `qwen` (real mode) |
| `SEARCH_PROVIDER` | `str` | `'tavily'` | `tavily` or `google` (real mode) |
| `OCR_PROVIDER` | `str` | `'real'` | real (Google Vision) \| tesseract (local binary) |
| `TESSERACT_LANG` | `str` | `'eng'` | e.g. "eng+hin"; the language packs must be installed |
| `TESSERACT_CMD` | `str` | `''` | path to the tesseract binary if it is not on PATH |
| `EMBEDDING_PROVIDER` | `str` | `'real'` | only `real` (an OpenAI-compatible embeddings endpoint) |
| `VECTOR_STORE_PROVIDER` | `str` | `'qdrant'` | only `qdrant` |
| `GOV_PROVIDER` | `str` | `'guided'` | `guided`: the app prepares text and links; it does not submit to any government portal |

## LLM credentials

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | `str` | `''` | Anthropic API key |
| `ANTHROPIC_MODEL` | `str` | `''` | Claude model id to use (required when `LLM_PROVIDER=claude`) |
| `QWEN_API_KEY` | `str` | `''` | key for the OpenAI-compatible Qwen endpoint |
| `QWEN_BASE_URL` | `str` | `''` | base URL of that endpoint (e.g. DashScope's compatible-mode URL) |
| `QWEN_MODEL` | `str` | `''` | model name on that endpoint |

## LLM call behaviour

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `LLM_TEMPERATURE` | `float` | `0.1` | OpenAI-compatible providers (Qwen) only; not sent to Claude |

## Policy agent tool calling

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `POLICY_AGENT_TOOLS` | `bool` | `False` | let the model request extra web searches through tool calling (bounded; results are still classified and grounded) |
| `POLICY_MAX_EXTRA_SEARCHES` | `int` | `3` | cap on those extra searches per run |
| `LLM_MAX_TOKENS` | `int` | `4096` | output cap per call; a truncated answer is an error, never accepted |
| `LLM_TIMEOUT_SECONDS` | `float` | `90.0` | per-request timeout for LLM calls |
| `LLM_MAX_RETRIES` | `int` | `3` | SDK-level retries for 429 / 5xx / connection errors (honours Retry-After) |

## LLM cost estimation

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `LLM_PRICE_INPUT_PER_MTOK` | `float | None` | `None` | USD per million input tokens, to estimate cost (unset = cost reported as unknown) |
| `LLM_PRICE_OUTPUT_PER_MTOK` | `float | None` | `None` | USD per million output tokens |
| `ANTHROPIC_DISABLE_THINKING` | `bool` | `True` | sent as thinking={type: disabled}; needed because a tool call is forced |
| `QWEN_JSON_MODE` | `bool` | `True` | send response_format=json_object (disable if your server rejects it) |

## Web search behaviour

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `SEARCH_OFFICIAL_DOMAINS` | `str` | `'gov.in,nic.in'` | treated as official sources |
| `SEARCH_PREFERRED_DOMAINS` | `str` | `''` | ranked ahead of other secondary sources |
| `SEARCH_BLOCKED_DOMAINS` | `str` | `''` | never shown, never cited |
| `SEARCH_MAX_AGE_DAYS` | `int` | `730` | published dates older than this are flagged as possibly outdated |
| `SEARCH_TIMEOUT_SECONDS` | `float` | `20.0` | per-request timeout for search calls |
| `SEARCH_MAX_RETRIES` | `int` | `2` | extra attempts on 429 / 5xx / timeouts |
| `TAVILY_API_KEY` | `str` | `''` | Tavily API key |
| `GOOGLE_SEARCH_API_KEY` | `str` | `''` | Google Programmable Search (Custom Search JSON API) key |
| `GOOGLE_SEARCH_ENGINE_ID` | `str` | `''` | the search engine id (`cx`) for that key |
| `OCR_API_KEY` | `str` | `''` | Google Cloud Vision API key (`OCR_PROVIDER=real`) |
| `OCR_LOW_CONFIDENCE` | `float` | `0.8` | OCR text below this mean confidence is flagged for review |
| `OCR_MAX_PAGES` | `int` | `20` | pages OCR'd per scanned PDF; the rest are skipped and reported |
| `OCR_MAX_IMAGE_BYTES` | `int` | `7000000` | keeps the base64 request under Google Vision's documented 10 MB limit |
| `OCR_TIMEOUT_SECONDS` | `float` | `60.0` | per-request timeout for OCR |
| `OCR_MAX_RETRIES` | `int` | `2` | extra attempts on 429 / 5xx / timeouts |
| `EXTRACTION_ASYNC_MIN_BYTES` | `int` | `1000000` | larger uploads are processed in the background |
| `EXTRACTION_ASYNC_MIN_PAGES` | `int` | `8` | PDFs with more pages are processed in the background |
| `EMBEDDING_API_KEY` | `str` | `''` | key for the embeddings endpoint |
| `EMBEDDING_BASE_URL` | `str` | `''` | OpenAI-compatible base URL (the client calls `{base}/embeddings`) |
| `EMBEDDING_MODEL` | `str` | `''` | embedding model name (changing it needs a new `RAG_COLLECTION`) |

## RAG

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `RAG_COLLECTION` | `str` | `'legal_documents'` | Qdrant collection holding the legal knowledge base |
| `RAG_JURISDICTION` | `str` | `'IN'` | documents must carry this jurisdiction; empty disables the filter |
| `RAG_TOP_K` | `int` | `6` | passages retrieved per question |
| `RAG_MIN_SCORE` | `float` | `0.0` | similarity floor; scores depend on the embedding model, tune with the eval script |
| `RAG_RERANK` | `str` | `'none'` | none \| lexical (BM25 fused with the vector order; measure with eval_retrieval --compare) |
| `RAG_RERANK_WEIGHT` | `float` | `0.5` | 0 = vector order only, 1 = lexical order only |
| `RAG_CHUNK_CHARS` | `int` | `1200` | target chunk size when ingesting documents |
| `RAG_CHUNK_OVERLAP` | `int` | `150` | characters of overlap between consecutive chunks of one section |
| `RAG_MAX_VERIFICATION_AGE_DAYS` | `int` | `365` | a document last verified longer ago than this is flagged for re-verification |
| `EMBEDDING_BATCH_SIZE` | `int` | `64` | texts per embeddings request |
| `VECTOR_TIMEOUT_SECONDS` | `float` | `30.0` | timeout for Qdrant and embedding requests |
| `VECTOR_MAX_RETRIES` | `int` | `2` | retries for Qdrant and embedding requests |
| `QDRANT_URL` | `str` | `'http://localhost:6333'` | Qdrant server URL |
| `QDRANT_API_KEY` | `str` | `''` | Qdrant API key (empty = none) |
| `SMTP_HOST` | `str` | `''` | SMTP server (`NOTIFY_PROVIDER=smtp`) |
| `SMTP_PORT` | `int` | `587` | SMTP port |
| `SMTP_USER` | `str` | `''` | SMTP username (empty = no login; refused with `SMTP_SECURITY=none`) |
| `SMTP_PASSWORD` | `str` | `''` | SMTP password |
| `SMTP_FROM` | `str` | `''` | sender address for SMTP (and the fallback for `EMAIL_FROM`) |
| `SMTP_SECURITY` | `str` | `'starttls'` | starttls \| ssl \| none ('none' is refused when SMTP_USER is set) |
| `NOTIFY_PROVIDER` | `str` | `'smtp'` | smtp \| resend (used when MOCK_MODE=false) |
| `RESEND_API_KEY` | `str` | `''` | Resend API key (`NOTIFY_PROVIDER=resend`) |
| `EMAIL_FROM` | `str` | `''` | sender for the HTTP provider; falls back to SMTP_FROM |

## Email and notifications

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `NOTIFY_IN_MOCK_MODE` | `bool` | `False` | see the comment in `config.py`: lets mock mode send through a loopback SMTP server for manual testing |
| `FRONTEND_BASE_URL` | `str` | `'http://localhost:5173'` | links in emails point here (token in the #fragment) |
| `VERIFY_TOKEN_HOURS` | `int` | `24` | lifetime of an email-verification link |
| `RESET_TOKEN_MINUTES` | `int` | `30` | lifetime of a password-reset link |
| `EMAIL_MAX_ATTEMPTS` | `int` | `4` | delivery attempts before an email is marked failed |
| `EMAIL_RATE_PER_HOUR` | `int` | `3` | security emails (verify/reset) per recipient per hour |
| `EMAIL_DAILY_CAP` | `int` | `20` | all emails per recipient per 24 h |
| `APPROVAL_REMINDER_HOURS` | `int` | `24` | hours after which a draft still awaiting approval triggers one reminder email |

## Variables that are not part of `Settings`

| Variable | Used by | Meaning |
|---|---|---|
| `POSTGRES_PASSWORD` | `docker-compose*.yml` | password of the bundled PostgreSQL; required by the production overlay |
| `FRONTEND_BIND`, `FRONTEND_PORT` | `docker-compose.prod.yml` | interface and port the frontend container is published on (default `127.0.0.1:8080`) |
| `COMPOSE_FILES` | `scripts/backup.sh`, `scripts/restore.sh` | compose `-f` arguments, e.g. `-f docker-compose.yml -f docker-compose.prod.yml` |
| `PGHOST` `PGPORT` `PGUSER` `PGPASSWORD` `PGDATABASE`, `STORAGE_DIR`, `RESTORE_STORAGE_DIR` | backup/restore scripts in `direct` mode | PostgreSQL connection (standard libpq variables) and the storage directories |
| `VITE_API_BASE_URL` | frontend build | API origin baked into the bundle; empty = same origin (nginx proxies `/api`) |
| `INSTALL_TESSERACT`, `TESSERACT_LANGS` | backend Docker build args | install the Tesseract OCR engine (and extra language packs) into the image |
| `TEST_DATABASE_URL`, `TEST_CHECKPOINT_BACKEND` | test suite | run the tests against PostgreSQL (`postgres`) instead of SQLite |
| `RESOLVEAI_LIVE_TESTS=1`, `LIVE_TEST_EMAIL_TO` | `backend/tests_live` | opt in to the live-provider suite; recipient for the live email test (your own address) |
| `PLAYWRIGHT_CHROME_PATH`, `E2E_BASE_URL` | frontend e2e | use a system Chrome; point the tests at an already-running app |

