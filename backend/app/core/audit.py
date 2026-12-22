"""Audit trail: ``record()`` writes one row in its own short transaction and never raises.

Call it *after* the request's own commit so it cannot hold up (or be rolled back with) the work it describes.
"""

import logging
import random
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from app.core import audit_chain
from app.core.context import get_client_ip, get_request_id, mask_ip
from app.db import session as _session
from app.models.audit import AuditEvent

logger = logging.getLogger("resolveai.audit")

# Detail values are plain facts (counts, ids, categories). Anything that looks like a secret is dropped, not logged.
_FORBIDDEN_KEYS = ("password", "token", "secret", "authorization", "key", "text", "body", "content")


def _clean(detail: dict[str, Any] | None) -> dict[str, Any] | None:
    if not detail:
        return None
    return {k: v for k, v in detail.items() if not any(f in k.lower() for f in _FORBIDDEN_KEYS)}


_CHAIN_RETRIES = 8


def record(event: str, *, user_id: uuid.UUID | None = None, outcome: str = "ok", detail: dict[str, Any] | None = None) -> None:
    try:
        request_id, ip, clean = get_request_id(), mask_ip(get_client_ip()), _clean(detail)
        for attempt in range(_CHAIN_RETRIES):
            with _session.SessionLocal() as db:
                row = AuditEvent(event=event, outcome=outcome, user_id=user_id, request_id=request_id, ip=ip,
                                 detail=clean, created_at=datetime.now(timezone.utc))
                audit_chain.seal(db, row)
                db.add(row)
                try:
                    db.commit()
                    break
                except IntegrityError:  # another writer took this seq; re-read the head and try again
                    db.rollback()
                    if attempt == _CHAIN_RETRIES - 1:
                        raise
                    time.sleep(random.uniform(0, 0.01 * (attempt + 1)))
        logger.info("audit event=%s outcome=%s user_id=%s", event, outcome, user_id)
    except Exception:  # an audit failure must never break the request; it is loud in the logs instead
        logger.exception("audit_write_failed event=%s", event)


def purge_older_than(days: int) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with _session.SessionLocal() as db:
        n = db.execute(delete(AuditEvent).where(AuditEvent.created_at < cutoff)).rowcount or 0
        db.commit()
    return n
