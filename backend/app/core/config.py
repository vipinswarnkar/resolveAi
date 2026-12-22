from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT = Path(__file__).resolve().parents[3]
_BACKEND = Path(__file__).resolve().parents[2]

DEFAULT_DEV_SECRET = "change-me-in-development-only"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(_ROOT / ".env"), str(_BACKEND / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core
    app_env: str = "development"
    mock_mode: bool = True
    log_level: str = "INFO"
    log_format: str = "text"                # text | json (json recommended in containers)
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # Database
    database_url: str = "sqlite:///./resolveai.db"   # postgres:// and postgresql:// (as Neon and Render print them) are accepted and rewritten for psycopg 3
    db_pool_size: int = 3                   # connections kept open per process (PostgreSQL). Free tiers allow few: keep this small
    db_max_overflow: int = 2                # extra connections allowed under load
    db_pool_recycle_seconds: int = 240      # replace connections older than this (serverless Postgres closes idle ones after ~5 minutes)
    db_connect_timeout_seconds: int = 20    # fail a connection attempt after this long (a suspended Neon database needs a few seconds to wake)
    checkpoint_pool_max: int = 3            # LangGraph checkpoint connections (PostgreSQL checkpoints only)

    # Auth
    jwt_secret_key: str = DEFAULT_DEV_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_reuse_leeway_seconds: int = 10   # a just-used refresh token may be replayed this long (two tabs racing)
    refresh_token_expire_days: int = 7

    # Observability (Stage 9)
    admin_emails: str = ""                  # comma-separated; those accounts see /admin (verified email required in production)
    langsmith_tracing: bool = False         # optional LangSmith tracing of the LangGraph workflow
    langsmith_api_key: str = ""
    langsmith_project: str = "resolveai"
    langsmith_endpoint: str = ""
    tracing_include_content: bool = False   # False: inputs and outputs are hidden from traces (only ids, timings, names)

    # Hardening (Stage 8)
    trusted_proxy_hops: int = 0             # number of reverse proxies in front; 0 = never trust X-Forwarded-For
    docs_enabled: bool | None = None        # None = on outside production, off in production
    login_max_failures: int = 10            # failed sign-ins per account before a temporary block (in-process counter)
    login_lockout_minutes: int = 15
    export_rate_per_hour: int = 5
    audit_retention_days: int = 365
    auth_refresh_cookie: bool = False       # opt-in: carry the refresh token in an HttpOnly cookie instead of the JSON body
    cookie_secure: bool | None = None       # None = Secure in production only
    malware_scan: str = "off"               # off | clamav
    clamav_host: str = "localhost"
    clamav_port: int = 3310
    clamav_timeout_s: float = 10.0
    malware_scan_fail_closed: bool = True   # scanner unreachable => reject the upload (only when malware_scan != off)

    # Uploads
    storage_dir: str = "./storage"       # local backend root; also holds the SQLite checkpoint file by default
    max_upload_mb: int = 10
    # Public demo (see docs/FREE_DEMO_DEPLOYMENT.md). Requires MOCK_MODE=true: the demo never calls a paid provider.
    demo_mode: bool = False                 # true: enables guest sessions (POST /demo/session) and the guided demo in the UI
    demo_allow_registration: bool = False   # in demo mode open sign-up is closed (so no real consumer data is collected) unless this is true
    demo_session_ttl_hours: int = 6         # guest accounts, with all their data and files, are deleted after this long
    demo_max_active_sessions: int = 300     # new guest sessions are refused (503) while this many exist
    demo_sessions_per_ip_per_hour: int = 30 # guest sessions one client address may start per hour
    demo_sessions_per_hour_total: int = 200 # guest sessions all visitors together may start per hour (a ceiling that holds even if client addresses cannot be told apart behind a proxy)
    demo_resets_per_hour: int = 12          # "reset demo data" presses allowed per guest per hour
    demo_max_complaints: int = 6            # complaints one guest may hold
    demo_max_evidence_per_complaint: int = 5  # evidence files one guest may attach to a complaint
    demo_max_upload_kb: int = 1024          # per-file size limit for guests (the global MAX_UPLOAD_MB still applies)
    demo_max_investigations: int = 12       # investigations one guest may start (each guest is deleted after the TTL)
    # Spending caps (0 = off). See app/services/budget.py.
    budget_user_daily_investigations: int = 25
    budget_user_daily_drafts: int = 60
    budget_user_daily_cost_usd: float = 0.0
    budget_user_daily_tokens: int = 0
    budget_global_daily_cost_usd: float = 0.0
    budget_global_daily_tokens: int = 0
    budget_investigation_cost_usd: float = 0.0
    budget_investigation_tokens: int = 0
    mfa_encryption_key: str = ""          # Fernet key(s) for TOTP seeds; empty = derived from JWT_SECRET_KEY (see core/secrets_box.py)
    mfa_issuer: str = "ResolveAI"
    pii_redaction: bool = True           # strip Aadhaar/PAN/cards/OTPs/etc. from text sent to real LLM, search and embedding providers
    storage_backend: str = "local"       # local | s3 | database (file bytes in PostgreSQL: for hosts with an ephemeral disk, small files only)
    database_storage_max_mb: int = 40    # STORAGE_BACKEND=database: refuse new files once the stored total passes this (Neon free allows 500 MB overall)
    storage_encryption_keys: str = ""    # comma-separated Fernet keys; first encrypts, all decrypt (empty = off)
    s3_bucket: str = ""
    s3_prefix: str = ""
    s3_region: str = ""
    s3_endpoint_url: str = ""            # for MinIO / R2 / B2 (empty = AWS)
    s3_access_key_id: str = ""           # empty = boto3's standard credential chain (IAM role etc.)
    s3_secret_access_key: str = ""
    s3_sse: str = "AES256"               # AES256 | aws:kms | "" (none; not recommended)
    s3_kms_key_id: str = ""
    s3_addressing_style: str = "auto"    # auto | path | virtual

    # Workflow
    task_runner: str = "background"  # background | inline | celery
    redis_url: str = "redis://localhost:6379/0"
    checkpoint_backend: str = "sqlite"  # sqlite | memory | postgres
    checkpoint_sqlite_path: str = "./storage/checkpoints.sqlite"
    # Celery: a pending/running investigation with no activity for this long is treated as dead (worker lost).
    celery_stale_run_seconds: int = 900

    # Rate limiting
    rate_limit_backend: str = "auto"        # auto | memory | redis (see core/rate_limit.py)
    rate_limit_per_minute: int = 30

    # Provider selection (real mode)
    llm_provider: str = "claude"
    search_provider: str = "tavily"
    ocr_provider: str = "real"              # real (Google Vision) | tesseract (local binary)
    tesseract_lang: str = "eng"             # e.g. "eng+hin"; the language packs must be installed
    tesseract_cmd: str = ""                 # path to the tesseract binary if it is not on PATH
    embedding_provider: str = "real"
    vector_store_provider: str = "qdrant"
    gov_provider: str = "guided"

    # Credentials (never logged, never sent to the frontend)
    anthropic_api_key: str = ""
    anthropic_model: str = ""
    qwen_api_key: str = ""
    qwen_base_url: str = ""
    qwen_model: str = ""

    # LLM call behaviour (applies to every real LLM provider)
    llm_temperature: float = 0.1            # OpenAI-compatible providers (Qwen) only; not sent to Claude
    # Let the model propose extra web searches for the policy agent (bounded; results are still source-classified and grounded).
    policy_agent_tools: bool = False
    policy_max_extra_searches: int = 3
    llm_max_tokens: int = 4096              # output cap per call; a truncated answer is an error, never accepted
    llm_timeout_seconds: float = 90.0
    llm_max_retries: int = 3                # SDK-level retries for 429 / 5xx / connection errors (honours Retry-After)
    # Optional USD prices per million tokens, used only to ESTIMATE cost. Leave unset and cost is reported as unknown.
    llm_price_input_per_mtok: float | None = None
    llm_price_output_per_mtok: float | None = None
    anthropic_disable_thinking: bool = True  # sent as thinking={type: disabled}; needed because a tool call is forced
    qwen_json_mode: bool = True             # send response_format=json_object (disable if your server rejects it)
    # Web-search behaviour (Stage 4). Domain lists are comma-separated; matching includes subdomains.
    search_official_domains: str = "gov.in,nic.in"   # treated as official sources
    search_preferred_domains: str = ""               # ranked ahead of other secondary sources
    search_blocked_domains: str = ""                 # never shown, never cited
    search_max_age_days: int = 730                   # published dates older than this are flagged as possibly outdated
    search_timeout_seconds: float = 20.0
    search_max_retries: int = 2                      # extra attempts on 429 / 5xx / timeouts
    tavily_api_key: str = ""
    google_search_api_key: str = ""
    google_search_engine_id: str = ""
    ocr_api_key: str = ""
    ocr_low_confidence: float = 0.80        # OCR text below this mean confidence is flagged for review
    ocr_max_pages: int = 20                 # pages OCR'd per scanned PDF; the rest are skipped and reported
    ocr_max_image_bytes: int = 7_000_000    # keeps the base64 request under Google Vision's documented 10 MB limit
    ocr_timeout_seconds: float = 60.0
    ocr_max_retries: int = 2
    extraction_async_min_bytes: int = 1_000_000   # larger uploads are processed in the background
    extraction_async_min_pages: int = 8           # PDFs with more pages are processed in the background
    embedding_api_key: str = ""
    embedding_base_url: str = ""
    embedding_model: str = ""
    # RAG (Stage 5)
    rag_collection: str = "legal_documents"
    rag_jurisdiction: str = "IN"            # documents must carry this jurisdiction; empty disables the filter
    rag_top_k: int = 6
    rag_min_score: float = 0.0              # similarity floor; scores depend on the embedding model, tune with the eval script
    rag_rerank: str = "none"               # none | lexical (BM25 fused with the vector order; measure with eval_retrieval --compare)
    rag_rerank_weight: float = 0.5          # 0 = vector order only, 1 = lexical order only
    rag_chunk_chars: int = 1200
    rag_chunk_overlap: int = 150
    rag_max_verification_age_days: int = 365  # a document last verified longer ago than this is flagged for re-verification
    embedding_batch_size: int = 64
    vector_timeout_seconds: float = 30.0
    vector_max_retries: int = 2
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_security: str = "starttls"          # starttls | ssl | none ('none' is refused when SMTP_USER is set)
    notify_provider: str = "smtp"           # smtp | resend (used when MOCK_MODE=false)
    resend_api_key: str = ""
    email_from: str = ""                    # sender for the HTTP provider; falls back to SMTP_FROM
    # Mock mode never sends. This opt-in allows SMTP to a LOOPBACK host only (e.g. a local Mailpit) for manual testing.
    notify_in_mock_mode: bool = False
    frontend_base_url: str = "http://localhost:5173"   # links in emails point here (token in the #fragment)
    verify_token_hours: int = 24
    reset_token_minutes: int = 30
    email_max_attempts: int = 4
    email_rate_per_hour: int = 3            # security emails (verify/reset) per recipient per hour
    email_daily_cap: int = 20               # all emails per recipient per 24 h
    approval_reminder_hours: int = 24

    @field_validator("app_env")
    @classmethod
    def _normalise_env(cls, v: str) -> str:
        return v.lower().strip()

    @field_validator("database_url")
    @classmethod
    def _driver(cls, v: str) -> str:
        """Hosts print ``postgres://`` or ``postgresql://``; SQLAlchemy would then look for psycopg2, which is not installed."""
        v = v.strip()
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @model_validator(mode="after")
    def _production_guards(self) -> "Settings":
        if self.app_env == "production" and self.jwt_secret_key == DEFAULT_DEV_SECRET:
            raise ValueError("JWT_SECRET_KEY must be set to a strong secret in production")
        if self.app_env == "production":
            if len(self.jwt_secret_key) < 32:
                raise ValueError("JWT_SECRET_KEY must be at least 32 characters in production")
            if "*" in self.cors_origins:
                raise ValueError("CORS_ORIGINS must list explicit origins in production (no '*')")
        if self.app_env == "production" and not self.mock_mode:
            # password-reset and verification links are built from this; a localhost default would mail dead links
            host = self.frontend_base_url.split("://", 1)[-1].split("/")[0].split(":")[0].lower()
            if not self.frontend_base_url.startswith("https://") or host in ("localhost", "127.0.0.1", "::1"):
                raise ValueError("FRONTEND_BASE_URL must be the public https:// address of the app in production real mode")
        if self.rag_rerank not in ("none", "lexical"):
            raise ValueError("RAG_RERANK must be 'none' or 'lexical'")
        if not 0.0 <= self.rag_rerank_weight <= 1.0:
            raise ValueError("RAG_RERANK_WEIGHT must be between 0 and 1")
        if self.jwt_algorithm not in ("HS256", "HS384", "HS512"):
            raise ValueError("JWT_ALGORITHM must be an HMAC algorithm (HS256/HS384/HS512)")
        if self.log_format not in ("text", "json"):
            raise ValueError("LOG_FORMAT must be 'text' or 'json'")
        if self.rate_limit_backend not in ("auto", "memory", "redis"):
            raise ValueError("RATE_LIMIT_BACKEND must be 'auto', 'memory' or 'redis'")
        if self.storage_backend not in ("local", "s3", "database"):
            raise ValueError("STORAGE_BACKEND must be 'local', 's3' or 'database'")
        if self.storage_backend == "database" and self.database_url.startswith("sqlite") and self.app_env == "production":
            raise ValueError("STORAGE_BACKEND=database needs PostgreSQL in production")
        if self.demo_mode and not self.mock_mode:
            # the public demo must never reach a paid provider, and must never turn a real deployment into a mock one by accident
            raise ValueError("DEMO_MODE=true requires MOCK_MODE=true (the public demo only uses simulated providers)")
        if self.demo_mode and self.admin_emails.strip():
            raise ValueError("ADMIN_EMAILS must be empty when DEMO_MODE=true (a public demo has no administrator account)")
        if self.demo_mode and self.app_env == "production" and self.demo_allow_registration:
            raise ValueError("DEMO_ALLOW_REGISTRATION=true is not allowed in production: the public demo must not collect real accounts")
        if self.storage_backend == "s3" and not self.s3_bucket:
            raise ValueError("S3_BUCKET is required when STORAGE_BACKEND=s3")
        if self.s3_sse not in ("AES256", "aws:kms", ""):
            raise ValueError("S3_SSE must be 'AES256', 'aws:kms' or empty")
        if bool(self.s3_access_key_id) != bool(self.s3_secret_access_key):
            raise ValueError("S3_ACCESS_KEY_ID and S3_SECRET_ACCESS_KEY must be set together (or both empty)")
        if self.malware_scan not in ("off", "clamav"):
            raise ValueError("MALWARE_SCAN must be 'off' or 'clamav'")
        return self

    @property
    def admin_email_set(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.admin_emails.split(",") if e.strip())

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def docs_on(self) -> bool:
        return self.docs_enabled if self.docs_enabled is not None else not self.is_production

    @property
    def cookie_is_secure(self) -> bool:
        return self.cookie_secure if self.cookie_secure is not None else self.is_production

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def storage_path(self) -> Path:
        p = Path(self.storage_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
