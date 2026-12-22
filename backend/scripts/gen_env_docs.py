"""Generate docs/ENVIRONMENT_VARIABLES.md from the ``Settings`` class so the list can never drift from the code.

    python scripts/gen_env_docs.py            # rewrite the file
    python scripts/gen_env_docs.py --check    # exit 1 if it is out of date (used in CI)

Names, types and defaults come from ``app/core/config.py`` (parsed, not imported, so no environment is read); the
explanation of each variable is the comment next to it in that file. Defaults of secret-looking variables are never printed.
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "app" / "core" / "config.py"
OUT = ROOT.parent / "docs" / "ENVIRONMENT_VARIABLES.md"
SECRET = re.compile(r"(key|secret|password|token)", re.I)
SECRET_OK = re.compile(r"(_ttl|_minutes|_days|_seconds|max_tokens|_tokens|usd|expire|algorithm|leeway|_hours|_per_)", re.I)  # look secret, are numbers/names

DESCRIPTIONS = {
    "APP_ENV": "`development` or `production`. Production enforces a strong `JWT_SECRET_KEY`, explicit `CORS_ORIGINS`, Secure cookies and hides `/docs`",
    "MOCK_MODE": "`true`: every provider is a labelled simulation, nothing leaves the process. `false`: real providers; a missing key is an error, never a fallback",
    "LOG_LEVEL": "Python log level",
    "API_V1_PREFIX": "URL prefix of the versioned API",
    "CORS_ORIGINS": "comma-separated browser origins allowed to call the API (no `*` in production)",
    "DATABASE_URL": "SQLAlchemy URL: `sqlite:///...` for development, `postgresql+psycopg://user:pw@host/db` in production",
    "JWT_SECRET_KEY": "HMAC key for access and refresh tokens (32+ random characters in production; the dev default is refused there)",
    "JWT_ALGORITHM": "HMAC algorithm: HS256, HS384 or HS512",
    "ACCESS_TOKEN_EXPIRE_MINUTES": "lifetime of an access token",
    "REFRESH_TOKEN_EXPIRE_DAYS": "lifetime of a refresh token (single-use, rotated on every refresh)",
    "LANGSMITH_API_KEY": "LangSmith key (only used when `LANGSMITH_TRACING=true`)",
    "LANGSMITH_PROJECT": "LangSmith project name",
    "LANGSMITH_ENDPOINT": "LangSmith endpoint override (empty = the SDK default)",
    "LOGIN_LOCKOUT_MINUTES": "how long an account is blocked after `LOGIN_MAX_FAILURES` failures",
    "EXPORT_RATE_PER_HOUR": "personal-data exports one user may request per hour",
    "AUDIT_RETENTION_DAYS": "audit events older than this are purged by the maintenance task (the hash chain restarts at the oldest kept row)",
    "CLAMAV_HOST": "ClamAV daemon host (only when `MALWARE_SCAN=clamav`)",
    "CLAMAV_PORT": "ClamAV daemon port",
    "CLAMAV_TIMEOUT_S": "seconds to wait for a scan",
    "MAX_UPLOAD_MB": "largest evidence upload accepted, in MB",
    "BUDGET_USER_DAILY_INVESTIGATIONS": "investigations one user may start per 24 h (0 = unlimited)",
    "BUDGET_USER_DAILY_DRAFTS": "drafts one user may generate per 24 h (0 = unlimited)",
    "BUDGET_USER_DAILY_COST_USD": "estimated LLM spend one user may cause per 24 h (needs `LLM_PRICE_*`; 0 = off)",
    "BUDGET_USER_DAILY_TOKENS": "LLM tokens one user may use per 24 h (0 = off)",
    "BUDGET_GLOBAL_DAILY_COST_USD": "estimated LLM spend for all users per 24 h; new work is refused above it (0 = off)",
    "BUDGET_GLOBAL_DAILY_TOKENS": "LLM tokens for all users per 24 h (0 = off)",
    "BUDGET_INVESTIGATION_COST_USD": "a running investigation is stopped when its own estimated cost passes this (0 = off)",
    "BUDGET_INVESTIGATION_TOKENS": "a running investigation is stopped when its tokens pass this (0 = off)",
    "MFA_ISSUER": "name shown in authenticator apps",
    "S3_BUCKET": "bucket for `STORAGE_BACKEND=s3`",
    "S3_PREFIX": "key prefix inside the bucket",
    "S3_REGION": "bucket region",
    "S3_SECRET_ACCESS_KEY": "secret for `S3_ACCESS_KEY_ID` (empty = boto3's credential chain)",
    "S3_KMS_KEY_ID": "KMS key id when `S3_SSE=aws:kms`",
    "REDIS_URL": "Redis for the Celery broker and the shared rate limiter",
    "CHECKPOINT_SQLITE_PATH": "file for LangGraph checkpoints when `CHECKPOINT_BACKEND=sqlite`",
    "CELERY_STALE_RUN_SECONDS": "a running investigation with no activity for this long is failed so it can be resumed",
    "RATE_LIMIT_PER_MINUTE": "requests per minute per client on rate-limited public endpoints",
    "LLM_PROVIDER": "`claude` or `qwen` (real mode)",
    "SEARCH_PROVIDER": "`tavily` or `google` (real mode)",
    "EMBEDDING_PROVIDER": "only `real` (an OpenAI-compatible embeddings endpoint)",
    "VECTOR_STORE_PROVIDER": "only `qdrant`",
    "GOV_PROVIDER": "`guided`: the app prepares text and links; it does not submit to any government portal",
    "ANTHROPIC_API_KEY": "Anthropic API key",
    "ANTHROPIC_MODEL": "Claude model id to use (required when `LLM_PROVIDER=claude`)",
    "QWEN_API_KEY": "key for the OpenAI-compatible Qwen endpoint",
    "QWEN_BASE_URL": "base URL of that endpoint (e.g. DashScope's compatible-mode URL)",
    "QWEN_MODEL": "model name on that endpoint",
    "POLICY_AGENT_TOOLS": "let the model request extra web searches through tool calling (bounded; results are still classified and grounded)",
    "POLICY_MAX_EXTRA_SEARCHES": "cap on those extra searches per run",
    "LLM_TIMEOUT_SECONDS": "per-request timeout for LLM calls",
    "LLM_PRICE_INPUT_PER_MTOK": "USD per million input tokens, to estimate cost (unset = cost reported as unknown)",
    "LLM_PRICE_OUTPUT_PER_MTOK": "USD per million output tokens",
    "SEARCH_TIMEOUT_SECONDS": "per-request timeout for search calls",
    "TAVILY_API_KEY": "Tavily API key",
    "GOOGLE_SEARCH_API_KEY": "Google Programmable Search (Custom Search JSON API) key",
    "GOOGLE_SEARCH_ENGINE_ID": "the search engine id (`cx`) for that key",
    "OCR_API_KEY": "Google Cloud Vision API key (`OCR_PROVIDER=real`)",
    "OCR_TIMEOUT_SECONDS": "per-request timeout for OCR",
    "OCR_MAX_RETRIES": "extra attempts on 429 / 5xx / timeouts",
    "EMBEDDING_API_KEY": "key for the embeddings endpoint",
    "EMBEDDING_BASE_URL": "OpenAI-compatible base URL (the client calls `{base}/embeddings`)",
    "EMBEDDING_MODEL": "embedding model name (changing it needs a new `RAG_COLLECTION`)",
    "RAG_COLLECTION": "Qdrant collection holding the legal knowledge base",
    "RAG_TOP_K": "passages retrieved per question",
    "RAG_CHUNK_CHARS": "target chunk size when ingesting documents",
    "RAG_CHUNK_OVERLAP": "characters of overlap between consecutive chunks of one section",
    "EMBEDDING_BATCH_SIZE": "texts per embeddings request",
    "VECTOR_TIMEOUT_SECONDS": "timeout for Qdrant and embedding requests",
    "VECTOR_MAX_RETRIES": "retries for Qdrant and embedding requests",
    "QDRANT_URL": "Qdrant server URL",
    "QDRANT_API_KEY": "Qdrant API key (empty = none)",
    "SMTP_HOST": "SMTP server (`NOTIFY_PROVIDER=smtp`)",
    "SMTP_PORT": "SMTP port",
    "SMTP_USER": "SMTP username (empty = no login; refused with `SMTP_SECURITY=none`)",
    "SMTP_PASSWORD": "SMTP password",
    "SMTP_FROM": "sender address for SMTP (and the fallback for `EMAIL_FROM`)",
    "RESEND_API_KEY": "Resend API key (`NOTIFY_PROVIDER=resend`)",
    "NOTIFY_IN_MOCK_MODE": "see the comment in `config.py`: lets mock mode send through a loopback SMTP server for manual testing",
    "VERIFY_TOKEN_HOURS": "lifetime of an email-verification link",
    "RESET_TOKEN_MINUTES": "lifetime of a password-reset link",
    "EMAIL_MAX_ATTEMPTS": "delivery attempts before an email is marked failed",
    "APPROVAL_REMINDER_HOURS": "hours after which a draft still awaiting approval triggers one reminder email",
}

TITLES = {
    "Celery": "Celery workers",
    "Credentials": "LLM credentials",
    "Let the model propose extra web searches for the policy agent": "Policy agent tool calling",
    "Optional USD prices per million tokens, used only to ESTIMATE cost": "LLM cost estimation",
    "Mock mode never sends": "Email and notifications",
    "Spending caps": "Spending caps (0 = off)",
    "Provider selection": "Provider selection (real mode)",
    "Web-search behaviour": "Web search behaviour",
}

HEADER = """# Environment variables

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
"""

FOOTER = """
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
"""


missing: list[str] = []


def parse() -> list[tuple[str, list[tuple[str, str, str, str]]]]:
    src = CONFIG.read_text()
    lines = src.splitlines()
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Settings")
    sections: list[tuple[str, list]] = [("General", [])]
    section_at = {i + 1: m.group(1).strip() for i, ln in enumerate(lines) if (m := re.match(r"^    # (.+)$", ln))}
    for node in cls.body:
        if not (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)):
            continue
        # a full-line comment directly above starts/continues a section (the first words are its title)
        above = node.lineno - 1
        while above in section_at:
            title = section_at[above]
            if len(sections[-1][1]) or sections[-1][0] == "General" and not sections[-1][1]:
                if sections[-1][0] != title:
                    sections.append((title, []))
            above -= 1
        name = node.target.id
        ann = ast.unparse(node.annotation)
        default = ast.unparse(node.value) if node.value is not None else "(required)"
        end = lines[node.end_lineno - 1][node.end_col_offset:]
        m = re.search(r"#\s*(.*)$", end)
        comment = m.group(1).strip() if m else DESCRIPTIONS.get(name.upper(), "")
        if not comment:
            missing.append(name.upper())
        if SECRET.search(name) and not SECRET_OK.search(name) and default not in ('""', "''", "False", "None"):
            default = "(set by you)"
        sections[-1][1].append((name.upper(), ann, default, comment))
    return [s for s in sections if s[1]]


def render() -> str:
    out = [HEADER]
    parsed = parse()
    if missing:
        raise SystemExit("These settings have no description (add a comment in config.py or an entry in DESCRIPTIONS): "
                         + ", ".join(sorted(set(missing))))
    for title, rows in parsed:
        title = re.sub(r"\s*\(Stage \d+\)", "", title)
        title = re.split(r"[.:(]", title)[0].strip() or title
        title = TITLES.get(title, title)
        out.append(f"\n## {title}\n\n| Variable | Type | Default | Meaning |\n|---|---|---|---|")
        for name, ann, default, comment in rows:
            d = default if default in ("(set by you)", "(required)") else f"`{default}`"
            out.append(f"| `{name}` | `{ann}` | {d} | {comment.replace('|', '\\|')} |")
    out.append(FOOTER)
    return "\n".join(out) + "\n"


def main() -> int:
    text = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text() != text:
            print("docs/ENVIRONMENT_VARIABLES.md is out of date: run python backend/scripts/gen_env_docs.py", file=sys.stderr)
            return 1
        print("up to date")
        return 0
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
