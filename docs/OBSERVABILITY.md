# Observability

What the platform records about itself, where to see it, and what is **not** covered. Nothing below records prompts,
model output, complaint text, document text, passwords, tokens or API keys. Metrics, logs and the admin pages carry
identifiers, names, counts, durations and token totals only.

## Logs

* `LOG_FORMAT=text` (default) or `json` (one object per line; `docker-compose.yml` sets `json`).
* Every record carries, when set: `request_id`, `investigation_id`, `execution_id` and `agent`. They are attached when the
  record is created, so any log handler sees them. Inside an agent run, even the lines written by provider adapters carry
  the agent and execution id.
* JSON records have `ts` (UTC), `level`, `logger`, `msg` and the ids above. Exceptions are reduced to `exc_type` and a
  redacted, truncated `exc_message`; **no tracebacks** are emitted in JSON because they can quote user data.
* Redaction masks `password`, `token`, `secret`, `authorization` and `api_key` values in every message. Vendor SDK and HTTP
  loggers are pinned to WARNING so request bodies cannot be written at DEBUG.
* `resolveai.access`: one line per request with method, **route template** (`/complaints/{complaint_id}`), status and
  duration. No raw path, no query string, no ids from the URL. `/health` is skipped.
* `provider_call ...` (logger `resolveai.llm`): kind, task, provider, model, tokens, estimated cost, latency, outcome,
  retries and the provider's own request id.
* `agent_run agent=... status=... attempt=... ms=...` and `workflow_run_finished ...` per run.
* The response header `X-Request-ID` echoes a well-formed inbound id or a generated one; quote it when reporting a problem.

## Where durations, tokens and cost live

| What | Where | Lifetime |
|---|---|---|
| Per-agent start/end, attempt, status, LLM provider/model, calls, failed calls, tokens, estimated cost, LLM latency | `agent_executions` table | Durable |
| Workflow events (started, retrying, degraded, paused, finished) | `investigation_events` table | Durable |
| Security events | `audit_events` table (see SECURITY.md) | `AUDIT_RETENTION_DAYS` |
| Request, provider-call and agent-run histograms | In-process memory (`observability/metrics.py`) | **This process only; reset on restart; not shared between API workers or Celery workers** |

Cost is an estimate: provider-reported tokens times the per-million-token prices you configure
(`LLM_PRICE_INPUT_PER_MTOK`, `LLM_PRICE_OUTPUT_PER_MTOK`). No vendor price list is built in. With no prices the cost is
shown as `n/a`, never `0`; an aggregate over executions with some unknown costs is flagged "partial".

**Retries.** HTTP adapters (search, OCR, embeddings, Qdrant, Resend) report how many extra attempts their own retry loop
made. The Claude and Qwen adapters use the vendor SDKs, which retry internally and do not expose the count, so LLM
`retries` is always 0. A repair re-prompt after invalid output appears as an extra `provider_call` and an
`llm_invalid_output` warning.

## Operations page (`/admin`)

A separate layout and route from the user app, backed by `/api/v1/admin/*`:

| Tab | Source |
|---|---|
| Overview: runtime configuration (mode, task runner, provider **names**, tracing state, scan mode), user/complaint/investigation/evidence/email/audit counts | Database + settings |
| Executions: latest 50 agent executions | `agent_executions` |
| Usage and cost: LLM calls, failures, tokens, estimated cost by provider/model over 24 h / 7 d / 30 d | `agent_executions` |
| Live metrics: provider calls, agents, HTTP routes with count, retries, avg, p95, max | In-process (scope stated on the page) |
| Audit: latest 50 security events across users | `audit_events` |

**Who can open it.** Only accounts whose email is listed in `ADMIN_EMAILS`. In `APP_ENV=production` the address must also
be verified, because anyone can register any address. Everyone else gets 403 from the API; the UI also redirects them.
With an empty list nobody is an administrator. There is no role management UI and no way to become an administrator from
inside the application.

**What it never shows:** complaint or document text, prompts or model output, investigation summaries, error message text
(only a "has error" flag), email addresses, names, secrets. Users appear as the first 8 characters of their id.
Opening the audit tab is itself written to the audit log.

## Optional LangSmith tracing

Off by default. It turns on only when `LANGSMITH_TRACING=true` **and** `LANGSMITH_API_KEY` is set; one without the other
leaves it off and says why on the Overview tab. When tracing is off, the legacy `LANGCHAIN_TRACING*` variables are forced
off too, so a stray host setting cannot trace behind the application's back.

A LangGraph trace would normally contain the whole state: the complaint, evidence text and drafts. Unless
`TRACING_INCLUDE_CONTENT=true`, the LangSmith client is told to hide every run's inputs and outputs, so a trace shows run
structure, node names, timings, errors, the investigation id and the mock-mode flag only.

**Verification.** `tests/test_observability.py` runs a real LangGraph with the real LangSmith client against a local
capture server in a subprocess, with canary strings in the graph's input and output. With content hidden neither canary
leaves the process; with `TRACING_INCLUDE_CONTENT=true` (the control) both do, and the investigation id is sent in both.
**Not verified:** anything involving the real LangSmith service, its authentication, or what its UI displays. If you turn
on `TRACING_INCLUDE_CONTENT`, complaint text and documents are sent to a third party.

## Not implemented

* A Prometheus/OpenTelemetry endpoint, cross-process metric aggregation, dashboards or alert rules. The in-memory metrics
  are for a quick look at one process; use your platform's log shipping and metrics for anything serious.
* Log shipping, retention or rotation (containers write to stdout; your platform collects it).
* Tracing of the Celery tasks outside the LangGraph run, or of SDK-internal LLM retries.
* Per-request cost attribution to a user (usage is per investigation and agent, not shown per account).
