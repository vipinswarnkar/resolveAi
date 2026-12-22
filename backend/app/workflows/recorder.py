"""Persistence of real workflow activity (executions, events, results) to the database.

Every function opens its own short transaction, so the background worker never holds locks.
The frontend reads these rows; nothing about progress is simulated client-side.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from app.db.session import session_scope
from app.models import (
    AgentExecution,
    Complaint,
    Investigation,
    InvestigationEvent,
    ResearchSource,
)
from app.services.events import record_event


def _uuid(v: Any) -> uuid.UUID:
    return v if isinstance(v, uuid.UUID) else uuid.UUID(str(v))


def emit(investigation_id, event_type: str, message: str, agent: str | None = None,
         payload: dict | None = None) -> int:
    with session_scope() as db:
        ev = InvestigationEvent(
            investigation_id=_uuid(investigation_id), event_type=event_type,
            agent_name=agent, message=message, payload=payload,
        )
        db.add(ev)
        db.flush()
        return ev.id


def start_execution(investigation_id, agent: str, input_summary: str, attempt: int) -> uuid.UUID:
    with session_scope() as db:
        ex = AgentExecution(
            investigation_id=_uuid(investigation_id), agent_name=agent, status="running",
            attempt=attempt, input_summary=input_summary,
        )
        db.add(ex)
        inv = db.get(Investigation, _uuid(investigation_id))
        if inv:
            inv.current_agent = agent
            inv.workflow_status = "running"
        db.flush()
        return ex.id


def finish_execution(exec_id, status: str, output_summary: str | None = None,
                     error: str | None = None, usage: dict[str, Any] | None = None) -> None:
    with session_scope() as db:
        ex = db.get(AgentExecution, exec_id)
        if ex:
            ex.status = status
            ex.output_summary = output_summary
            ex.error_message = error
            ex.completed_at = datetime.now(timezone.utc)
            for k, v in (usage or {}).items():
                if hasattr(ex, k):
                    setattr(ex, k, v)


def update_investigation(investigation_id, **fields: Any) -> None:
    with session_scope() as db:
        inv = db.get(Investigation, _uuid(investigation_id))
        if inv is None:
            return
        for k, v in fields.items():
            setattr(inv, k, v)


def cancel_requested(investigation_id) -> bool:
    with session_scope() as db:
        inv = db.get(Investigation, _uuid(investigation_id))
        return bool(inv and inv.cancel_requested_at is not None)


def close_dangling_executions(investigation_id, reason: str) -> int:
    """Mark executions left 'running' by a crashed process as failed, so a resumed run does not show them as live."""
    n = 0
    with session_scope() as db:
        for ex in db.scalars(select(AgentExecution).where(
                AgentExecution.investigation_id == _uuid(investigation_id), AgentExecution.status == "running")):
            ex.status, ex.error_message, ex.completed_at = "failed", reason, datetime.now(timezone.utc)
            n += 1
    return n


def set_complaint_status(complaint_id, status: str, event: tuple[str, str] | None = None) -> None:
    with session_scope() as db:
        c = db.get(Complaint, _uuid(complaint_id))
        if c is None:
            return
        c.status = status
        if event:
            record_event(db, c.id, event[0], event[1])


def complaint_event(complaint_id, event_type: str, description: str, meta: dict | None = None) -> None:
    with session_scope() as db:
        record_event(db, _uuid(complaint_id), event_type, description, meta)


def replace_sources(investigation_id, source_type: str, items: list[dict[str, Any]]) -> None:
    """Replace the investigation's research sources of one type (policy | legal | portal)."""
    with session_scope() as db:
        old = db.scalars(select(ResearchSource).where(
            ResearchSource.investigation_id == _uuid(investigation_id),
            ResearchSource.source_type == source_type))
        for o in old:
            db.delete(o)
        for it in items:
            db.add(ResearchSource(investigation_id=_uuid(investigation_id), source_type=source_type, **it))


def recover_interrupted(stale_after_seconds: int | None = None) -> int:
    """Fail investigations left 'pending' or 'running' by a process that died mid-run.

    * ``stale_after_seconds=None`` (in-process runners): the API process owns every run, so after a restart *all*
      pending/running runs are dead and are failed immediately.
    * ``stale_after_seconds=N`` (Celery): other workers may be running healthy runs, so only runs with no activity
      (``updated_at``) for N seconds are failed. Each agent step updates the row, so a live run is never stale.

    Paused runs (needs_info / awaiting_approval) are untouched; their state is checkpointed.
    Returns the number of investigations marked failed.
    """
    message = "The investigation was interrupted by a server restart. Resume it to continue from where it stopped."
    cutoff = None
    if stale_after_seconds is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_after_seconds)
    count = 0
    with session_scope() as db:
        stuck = db.scalars(
            select(Investigation).where(Investigation.workflow_status.in_(("pending", "running")))
        ).all()
        for inv in stuck:
            if cutoff is not None:
                last = inv.updated_at if inv.updated_at.tzinfo else inv.updated_at.replace(tzinfo=timezone.utc)
                if last > cutoff:
                    continue
            inv.workflow_status = "failed"
            inv.current_agent = None
            inv.error_message = message
            db.add(InvestigationEvent(investigation_id=inv.id, event_type="workflow_failed", message=message))
            complaint = db.get(Complaint, inv.complaint_id)
            if complaint is not None and complaint.status == "investigating":
                complaint.status = "draft"
                record_event(db, complaint.id, "investigation_failed", "Investigation interrupted; you can retry")
            count += 1
    return count
