"""Persistence of real workflow activity (executions, events, results) to the database.

Every function opens its own short transaction, so the background worker never holds locks.
The frontend reads these rows; nothing about progress is simulated client-side.
"""

import uuid
from datetime import datetime, timezone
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
                     error: str | None = None) -> None:
    with session_scope() as db:
        ex = db.get(AgentExecution, exec_id)
        if ex:
            ex.status = status
            ex.output_summary = output_summary
            ex.error_message = error
            ex.completed_at = datetime.now(timezone.utc)


def update_investigation(investigation_id, **fields: Any) -> None:
    with session_scope() as db:
        inv = db.get(Investigation, _uuid(investigation_id))
        if inv is None:
            return
        for k, v in fields.items():
            setattr(inv, k, v)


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
