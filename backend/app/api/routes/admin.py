"""Operator/developer monitoring. Separate from the user-facing API: every route needs an ADMIN_EMAILS account.

Returns metadata and aggregates only. It never returns complaint or document text, prompts, model output or secrets.
"""

from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Query, Response
from sqlalchemy import func, select

from app.api.deps import AdminUser, DbSession
from app.api.paging import set_total
from app.core import audit
from app.core.config import get_settings
from app.models import AgentExecution, AuditEvent, Complaint, EmailDelivery, Evidence, Investigation, User
from app.observability.metrics import metrics
from app.schemas.admin import (
    AdminMetrics, AdminOverview, AgentMetric, AuditRow, CountRow, ExecutionRow, ProviderMetric, RouteMetric,
    RuntimeInfo, TracingInfo, UsageReport, UsageRow,
)

router = APIRouter(prefix="/admin", tags=["Admin monitoring"])


def _counts(db, col, *where) -> list[CountRow]:
    q = select(col, func.count()).group_by(col).order_by(col)
    for w in where:
        q = q.where(w)
    return [CountRow(label=str(k), count=n) for k, n in db.execute(q)]


def _providers() -> dict[str, str]:
    s = get_settings()
    if s.mock_mode:
        names = {k: "mock" for k in ("llm", "search", "ocr", "embeddings", "vector_store")}
        names["notifier"] = "smtp (loopback test)" if s.notify_in_mock_mode else "mock"
        return names
    return {"llm": s.llm_provider, "search": s.search_provider, "ocr": s.ocr_provider,
            "embeddings": "openai-compatible", "vector_store": s.vector_store_provider, "notifier": s.notify_provider}


def _tracing() -> TracingInfo:
    s = get_settings()
    enabled = s.langsmith_tracing and bool(s.langsmith_api_key)
    reason = None if enabled else ("LANGSMITH_API_KEY is not set" if s.langsmith_tracing else "disabled")
    return TracingInfo(enabled=enabled, content_hidden=not s.tracing_include_content, reason=reason)


@router.get("/overview", response_model=AdminOverview, summary="Runtime configuration summary and counts")
def overview(admin: AdminUser, db: DbSession) -> AdminOverview:
    s = get_settings()
    now = datetime.now(timezone.utc)
    return AdminOverview(
        runtime=RuntimeInfo(
            environment=s.app_env, mock_mode=s.mock_mode, task_runner=s.task_runner, log_format=s.log_format,
            providers=_providers(), tracing=_tracing(), malware_scan=s.malware_scan, refresh_cookie=s.auth_refresh_cookie,
            started_at=metrics.started_at,
        ),
        users_total=db.scalar(select(func.count()).select_from(User)) or 0,
        users_verified=db.scalar(select(func.count()).select_from(User).where(User.email_verified_at.is_not(None))) or 0,
        complaints_by_status=_counts(db, Complaint.status),
        investigations_by_status=_counts(db, Investigation.workflow_status),
        evidence_by_status=_counts(db, Evidence.extraction_status),
        emails_7d=_counts(db, EmailDelivery.status, EmailDelivery.created_at >= now - timedelta(days=7)),
        audit_24h=[
            CountRow(label=f"{e}:{o}", count=n) for e, o, n in db.execute(
                select(AuditEvent.event, AuditEvent.outcome, func.count())
                .where(AuditEvent.created_at >= now - timedelta(hours=24))
                .group_by(AuditEvent.event, AuditEvent.outcome).order_by(AuditEvent.event, AuditEvent.outcome))
        ],
    )


@router.get("/executions", response_model=list[ExecutionRow], summary="Recent agent executions (durations, tokens, cost)")
def executions(
    admin: AdminUser, db: DbSession, response: Response,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    agent: Annotated[str | None, Query(max_length=30)] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
) -> list[ExecutionRow]:
    conds = [c for c in (AgentExecution.agent_name == agent if agent else None,
                         AgentExecution.status == status if status else None) if c is not None]
    set_total(response, db.scalar(select(func.count()).select_from(AgentExecution).where(*conds)) or 0)
    rows = db.scalars(select(AgentExecution).where(*conds).order_by(AgentExecution.started_at.desc(), AgentExecution.id)
                      .offset(offset).limit(limit))
    out = []
    for e in rows:
        dur = int((e.completed_at - e.started_at).total_seconds() * 1000) if e.completed_at else None
        out.append(ExecutionRow(
            id=str(e.id), investigation_id=str(e.investigation_id), agent_name=e.agent_name, status=e.status,
            attempt=e.attempt, started_at=e.started_at, duration_ms=dur, llm_provider=e.llm_provider,
            llm_model=e.llm_model, llm_calls=e.llm_calls, llm_failed_calls=e.llm_failed_calls,
            input_tokens=e.input_tokens, output_tokens=e.output_tokens, cost_usd=e.cost_usd,
            llm_latency_ms=e.llm_latency_ms, has_error=bool(e.error_message),
        ))
    return out


@router.get("/usage", response_model=UsageReport, summary="LLM usage and estimated cost by provider/model (from the database)")
def usage(admin: AdminUser, db: DbSession, hours: Annotated[int, Query(ge=1, le=24 * 90)] = 24) -> UsageReport:
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    rows = db.scalars(select(AgentExecution).where(AgentExecution.started_at >= since, AgentExecution.llm_calls > 0))
    agg: dict[tuple, dict] = {}
    for e in rows:
        a = agg.setdefault((e.llm_provider or "?", e.llm_model), {"calls": 0, "failed": 0, "tin": 0, "tout": 0, "cost": 0.0, "known": 0, "n": 0})
        a["calls"] += e.llm_calls
        a["failed"] += e.llm_failed_calls
        a["tin"] += e.input_tokens
        a["tout"] += e.output_tokens
        a["n"] += 1
        if e.cost_usd is not None:
            a["cost"] += e.cost_usd
            a["known"] += 1
    return UsageReport(window_hours=hours, rows=[
        UsageRow(provider=p, model=m, calls=a["calls"], failed_calls=a["failed"], input_tokens=a["tin"],
                 output_tokens=a["tout"], cost_usd=round(a["cost"], 6) if a["known"] else None,
                 cost_complete=a["known"] == a["n"])
        for (p, m), a in sorted(agg.items(), key=lambda kv: (kv[0][0], str(kv[0][1])))
    ])


@router.get("/metrics", response_model=AdminMetrics, summary="In-process request, provider and agent metrics (this process only)")
def get_metrics(admin: AdminUser) -> AdminMetrics:
    snap = metrics.snapshot()
    return AdminMetrics(
        since=snap["since"],
        scope="This API process only. Counters reset on restart and are not shared with other workers or Celery.",
        provider_calls=[ProviderMetric(**r) for r in snap["provider_calls"]],
        http=[RouteMetric(**{k: r[k] for k in RouteMetric.model_fields}) for r in snap["http"]],
        agents=[AgentMetric(**{k: r[k] for k in AgentMetric.model_fields}) for r in snap["agents"]],
    )


@router.get("/audit", response_model=list[AuditRow], summary="Recent audit events across all users")
def audit_events(
    admin: AdminUser, db: DbSession, response: Response,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    event: Annotated[str | None, Query(max_length=60)] = None,
    outcome: Annotated[str | None, Query(max_length=20)] = None,
) -> list[AuditRow]:
    audit.record("admin_viewed_audit", user_id=admin.id)
    conds = [c for c in (AuditEvent.event == event if event else None,
                         AuditEvent.outcome == outcome if outcome else None) if c is not None]
    set_total(response, db.scalar(select(func.count()).select_from(AuditEvent).where(*conds)) or 0)
    rows = db.scalars(select(AuditEvent).where(*conds).order_by(AuditEvent.created_at.desc(), AuditEvent.id)
                      .offset(offset).limit(limit))
    return [AuditRow(created_at=r.created_at, event=r.event, outcome=r.outcome,
                     user=str(r.user_id)[:8] if r.user_id else None, ip=r.ip, request_id=r.request_id) for r in rows]
