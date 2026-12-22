"""Operator-facing monitoring schemas. Metadata only: no complaint text, document text, prompts or credentials."""

from datetime import datetime

from pydantic import BaseModel


class TracingInfo(BaseModel):
    enabled: bool
    content_hidden: bool
    reason: str | None = None


class RuntimeInfo(BaseModel):
    environment: str
    mock_mode: bool
    task_runner: str
    log_format: str
    providers: dict[str, str]          # kind -> provider name or "mock"; never keys
    tracing: TracingInfo
    malware_scan: str
    refresh_cookie: bool
    started_at: datetime               # when this API process's in-memory metrics began


class CountRow(BaseModel):
    label: str
    count: int


class AdminOverview(BaseModel):
    runtime: RuntimeInfo
    users_total: int
    users_verified: int
    complaints_by_status: list[CountRow]
    investigations_by_status: list[CountRow]
    evidence_by_status: list[CountRow]
    emails_7d: list[CountRow]
    audit_24h: list[CountRow]


class ExecutionRow(BaseModel):
    id: str
    investigation_id: str
    agent_name: str
    status: str
    attempt: int
    started_at: datetime
    duration_ms: int | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_calls: int
    llm_failed_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None = None
    llm_latency_ms: int
    has_error: bool


class UsageRow(BaseModel):
    provider: str
    model: str | None = None
    calls: int
    failed_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None = None       # sum of the executions whose cost is known
    cost_complete: bool                 # False if any execution had no price configured


class UsageReport(BaseModel):
    window_hours: int
    rows: list[UsageRow]


class ProviderMetric(BaseModel):
    kind: str
    provider: str
    task: str
    outcome: str
    count: int
    retries: int
    avg_ms: int
    p50_ms: int
    p95_ms: int
    max_ms: int
    input_tokens: int
    output_tokens: int


class RouteMetric(BaseModel):
    method: str
    route: str
    status_class: str
    count: int
    avg_ms: int
    p95_ms: int


class AgentMetric(BaseModel):
    agent: str
    status: str
    count: int
    avg_ms: int
    p95_ms: int


class AdminMetrics(BaseModel):
    since: datetime
    scope: str
    provider_calls: list[ProviderMetric]
    http: list[RouteMetric]
    agents: list[AgentMetric]


class AuditRow(BaseModel):
    created_at: datetime
    event: str
    outcome: str
    user: str | None = None             # first 8 characters of the user id; not an email or name
    ip: str | None = None
    request_id: str | None = None
