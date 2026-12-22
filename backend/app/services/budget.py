"""Spending and usage caps for the AI features.

Why: a real LLM is billed per token. Without a ceiling, one script (or one buggy loop) can run up an unbounded bill.
Limits (0 = that limit is off):

  per user, rolling 24 h:   BUDGET_USER_DAILY_INVESTIGATIONS, BUDGET_USER_DAILY_DRAFTS,
                            BUDGET_USER_DAILY_COST_USD, BUDGET_USER_DAILY_TOKENS
  whole site, rolling 24 h: BUDGET_GLOBAL_DAILY_COST_USD, BUDGET_GLOBAL_DAILY_TOKENS
  per investigation:        BUDGET_INVESTIGATION_COST_USD, BUDGET_INVESTIGATION_TOKENS (checked between agents)

Spend comes from ``agent_executions`` (the provider-reported token counts and our price estimate). Cost needs
LLM_PRICE_*_PER_MTOK to be configured; token limits work without prices, so prefer them if you have not set prices.
An unknown cost is counted as zero, never guessed. The check is advisory between concurrent requests (two requests
that arrive together may both pass), so it bounds spend to the cap plus one in-flight run per user.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import get_settings
from app.core.errors import BudgetExceededError
from app.models import AgentExecution, Complaint, ComplaintDraft, Investigation

WINDOW = timedelta(hours=24)


@dataclass
class Usage:
    cost_usd: float = 0.0
    tokens: int = 0
    investigations: int = 0
    drafts: int = 0


def _since() -> datetime:
    return datetime.now(timezone.utc) - WINDOW


def _exec_usage(db: Session, *conds) -> tuple[float, int]:
    q = select(func.coalesce(func.sum(AgentExecution.cost_usd), 0.0),
               func.coalesce(func.sum(AgentExecution.input_tokens + AgentExecution.output_tokens), 0))
    for j in conds:
        q = q.where(j)
    cost, tokens = db.execute(q).one()
    return float(cost or 0.0), int(tokens or 0)


def user_usage(db: Session, user_id: uuid.UUID) -> Usage:
    since = _since()
    cost, tokens = db.execute(
        select(func.coalesce(func.sum(AgentExecution.cost_usd), 0.0),
               func.coalesce(func.sum(AgentExecution.input_tokens + AgentExecution.output_tokens), 0))
        .join(Investigation, Investigation.id == AgentExecution.investigation_id)
        .join(Complaint, Complaint.id == Investigation.complaint_id)
        .where(Complaint.user_id == user_id, AgentExecution.started_at >= since)).one()
    invs = db.scalar(select(func.count()).select_from(Investigation).join(Complaint, Complaint.id == Investigation.complaint_id)
                     .where(Complaint.user_id == user_id, Investigation.created_at >= since)) or 0
    drafts = db.scalar(select(func.count()).select_from(ComplaintDraft).join(Complaint, Complaint.id == ComplaintDraft.complaint_id)
                       .where(Complaint.user_id == user_id, ComplaintDraft.created_at >= since,
                              ComplaintDraft.origin == "ai")) or 0
    return Usage(float(cost or 0), int(tokens or 0), int(invs), int(drafts))


def global_usage(db: Session) -> Usage:
    cost, tokens = _exec_usage(db, AgentExecution.started_at >= _since())
    invs = db.scalar(select(func.count()).select_from(Investigation).where(Investigation.created_at >= _since())) or 0
    return Usage(cost, tokens, int(invs))


def _deny(scope: str, what: str, user_id: uuid.UUID | None) -> BudgetExceededError:
    audit.record("budget_exceeded", user_id=user_id, outcome="denied", detail={"scope": scope, "limit": what})
    if scope == "site":
        return BudgetExceededError("The AI service has reached its daily capacity. Please try again tomorrow.")
    return BudgetExceededError(
        f"You have reached the daily limit for {what}. It resets on a rolling 24-hour basis; please try again later.")


def check_user(db: Session, user_id: uuid.UUID, *, kind: str) -> None:
    """Call before starting work that spends money. ``kind`` is 'investigation' or 'draft'."""
    s = get_settings()
    g = global_usage(db) if (s.budget_global_daily_cost_usd or s.budget_global_daily_tokens) else None
    if g is not None:
        if s.budget_global_daily_cost_usd and g.cost_usd >= s.budget_global_daily_cost_usd:
            raise _deny("site", "cost", user_id)
        if s.budget_global_daily_tokens and g.tokens >= s.budget_global_daily_tokens:
            raise _deny("site", "tokens", user_id)
    if not any((s.budget_user_daily_investigations, s.budget_user_daily_drafts, s.budget_user_daily_cost_usd,
                s.budget_user_daily_tokens)):
        return
    u = user_usage(db, user_id)
    if kind == "investigation" and s.budget_user_daily_investigations and u.investigations >= s.budget_user_daily_investigations:
        raise _deny("user", f"investigations ({s.budget_user_daily_investigations} per day)", user_id)
    if kind == "draft" and s.budget_user_daily_drafts and u.drafts >= s.budget_user_daily_drafts:
        raise _deny("user", f"generated drafts ({s.budget_user_daily_drafts} per day)", user_id)
    if s.budget_user_daily_cost_usd and u.cost_usd >= s.budget_user_daily_cost_usd:
        raise _deny("user", "AI usage", user_id)
    if s.budget_user_daily_tokens and u.tokens >= s.budget_user_daily_tokens:
        raise _deny("user", "AI usage", user_id)


def check_running(db: Session, investigation_id: uuid.UUID, user_id: uuid.UUID | None) -> str | None:
    """Between agents of a running investigation. Returns a user-facing reason to stop, or None to continue."""
    s = get_settings()
    if s.budget_investigation_cost_usd or s.budget_investigation_tokens:
        cost, tokens = _exec_usage(db, AgentExecution.investigation_id == investigation_id)
        if s.budget_investigation_cost_usd and cost >= s.budget_investigation_cost_usd:
            return "This investigation reached its spending limit and was stopped."
        if s.budget_investigation_tokens and tokens >= s.budget_investigation_tokens:
            return "This investigation reached its usage limit and was stopped."
    try:
        if user_id is not None:
            check_user(db, user_id, kind="running")
        elif s.budget_global_daily_cost_usd or s.budget_global_daily_tokens:
            check_user(db, uuid.UUID(int=0), kind="running")
    except BudgetExceededError as exc:
        return exc.message if hasattr(exc, "message") else str(exc)
    return None
