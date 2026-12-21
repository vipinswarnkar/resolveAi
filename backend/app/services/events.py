from typing import Any

from sqlalchemy.orm import Session

from app.models import ComplaintEvent


def record_event(
    db: Session, complaint_id, event_type: str, description: str, meta: dict[str, Any] | None = None
) -> ComplaintEvent:
    """Append a timeline entry. Caller owns the transaction (commit)."""
    ev = ComplaintEvent(
        complaint_id=complaint_id, event_type=event_type, description=description, meta=meta
    )
    db.add(ev)
    return ev
