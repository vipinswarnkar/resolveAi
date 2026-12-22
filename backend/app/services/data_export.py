"""Machine-readable export of everything the platform holds about one user (data portability / access).

Generic column serialisation so new columns are included automatically; a short deny-list removes internal and secret
fields. File *contents* are not embedded: each evidence row lists its metadata and extracted text, and the originals stay
downloadable through the evidence endpoint.
"""

import enum
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.models import (
    AgentExecution, AuditEvent, Complaint, ComplaintDraft, ComplaintEvent, EmailDelivery, Evidence, FollowUp,
    Investigation, InvestigationEvent, ResearchSource, Submission, User,
)

_EXCLUDE = {"hashed_password", "token_version", "storage_path", "token_hash", "to_hash"}
EXPORT_FORMAT_VERSION = 1


def _json(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, (uuid.UUID, Decimal)):
        return str(v)
    if isinstance(v, enum.Enum):
        return v.value
    return v


def row(obj: Any) -> dict[str, Any]:
    m = inspect(obj).mapper
    return {a.key: _json(getattr(obj, a.key)) for a in m.column_attrs if a.columns[0].name not in _EXCLUDE and a.key not in _EXCLUDE}


def _rows(db: Session, model: Any, col: Any, ids: list[Any], order: Any = None) -> list[Any]:
    if not ids:
        return []
    q = select(model).where(col.in_(ids))
    return list(db.scalars(q.order_by(order) if order is not None else q))


def build_export(db: Session, user: User) -> dict[str, Any]:
    complaints = list(db.scalars(select(Complaint).where(Complaint.user_id == user.id).order_by(Complaint.created_at)))
    cids = [c.id for c in complaints]
    investigations = _rows(db, Investigation, Investigation.complaint_id, cids, Investigation.created_at)
    iids = [i.id for i in investigations]

    def by(rows: list[Any], attr: str) -> dict[Any, list[dict]]:
        out: dict[Any, list[dict]] = {}
        for r in rows:
            out.setdefault(getattr(r, attr), []).append(row(r))
        return out

    evidence = by(_rows(db, Evidence, Evidence.complaint_id, cids, Evidence.created_at), "complaint_id")
    drafts = by(_rows(db, ComplaintDraft, ComplaintDraft.complaint_id, cids, ComplaintDraft.created_at), "complaint_id")
    subs = by(_rows(db, Submission, Submission.complaint_id, cids, Submission.created_at), "complaint_id")
    follow = by(_rows(db, FollowUp, FollowUp.complaint_id, cids), "complaint_id")
    events = by(_rows(db, ComplaintEvent, ComplaintEvent.complaint_id, cids, ComplaintEvent.created_at), "complaint_id")
    invs = by(investigations, "complaint_id")
    sources = by(_rows(db, ResearchSource, ResearchSource.investigation_id, iids), "investigation_id")
    execs = by(_rows(db, AgentExecution, AgentExecution.investigation_id, iids, AgentExecution.started_at), "investigation_id")
    inv_events = by(_rows(db, InvestigationEvent, InvestigationEvent.investigation_id, iids, InvestigationEvent.id), "investigation_id")

    out_complaints = []
    for c in complaints:
        out_complaints.append({
            **row(c),
            "evidence": evidence.get(c.id, []),
            "drafts": drafts.get(c.id, []),
            "submissions": subs.get(c.id, []),
            "follow_ups": follow.get(c.id, []),
            "timeline": events.get(c.id, []),
            "investigations": [
                {**i, "research_sources": sources.get(uuid.UUID(i["id"]), []),
                 "agent_executions": execs.get(uuid.UUID(i["id"]), []),
                 "events": inv_events.get(uuid.UUID(i["id"]), [])}
                for i in invs.get(c.id, [])
            ],
        })

    deliveries = list(db.scalars(select(EmailDelivery).where(EmailDelivery.user_id == user.id).order_by(EmailDelivery.created_at)))
    audit = list(db.scalars(select(AuditEvent).where(AuditEvent.user_id == user.id).order_by(AuditEvent.created_at)))
    return {
        "format_version": EXPORT_FORMAT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "notes": [
            "Uploaded files are not embedded; download each original from the evidence endpoint.",
            "Passwords, session secrets, one-time tokens and internal storage paths are never included.",
            "AI-generated content in this export is labelled by its verification_status and is not legal advice.",
        ],
        "profile": row(user),
        "complaints": out_complaints,
        "email_log": [row(d) for d in deliveries],
        "security_events": [row(a) for a in audit],
    }
