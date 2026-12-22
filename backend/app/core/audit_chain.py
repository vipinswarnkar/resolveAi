"""Hash-chained audit log: tamper-evident, not tamper-proof.

Every audit row stores ``seq`` (1, 2, 3...), ``prev_hash`` (the previous row's hash) and ``row_hash`` =
SHA-256 over a canonical encoding of its own fields plus ``prev_hash``. Editing or deleting a row in the middle, or
reordering rows, breaks the chain at that point and ``verify`` reports where.

Limits, stated plainly: someone who can write to the database *and* knows this scheme can recompute the whole chain.
Truncating the newest rows is only detectable against a head hash recorded somewhere else (``head()``; the verify
CLI prints it so it can be stored off-box). Rows purged by the retention job from the *start* of the log are fine:
verification starts at the oldest remaining row and trusts its ``prev_hash`` as the anchor.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent

GENESIS = "0" * 64


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:  # SQLite returns naive datetimes; everything we write is UTC
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="microseconds")


def compute_hash(prev_hash: str, *, seq: int, created_at: datetime, event: str, outcome: str, user_id: Any,
                 request_id: str | None, ip: str | None, detail: dict | None) -> str:
    body = json.dumps(
        [prev_hash, seq, _iso(created_at), event, outcome, str(user_id) if user_id else None, request_id, ip, detail],
        sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def seal(db: Session, row: AuditEvent) -> None:
    """Fill seq/prev_hash/row_hash for a not-yet-flushed row. The unique index on ``seq`` makes concurrent writers
    collide (IntegrityError) instead of forking the chain; the caller retries."""
    last = db.execute(
        select(AuditEvent.seq, AuditEvent.row_hash).where(AuditEvent.seq.is_not(None)).order_by(AuditEvent.seq.desc()).limit(1)
    ).first()
    prev_seq, prev_hash = (last[0], last[1]) if last else (0, GENESIS)
    row.seq = prev_seq + 1
    row.prev_hash = prev_hash
    row.row_hash = compute_hash(
        prev_hash, seq=row.seq, created_at=row.created_at, event=row.event, outcome=row.outcome,
        user_id=row.user_id, request_id=row.request_id, ip=row.ip, detail=row.detail)


@dataclass
class ChainReport:
    ok: bool
    checked: int
    head: str | None
    first_bad_seq: int | None = None
    problem: str | None = None


def verify(db: Session, batch: int = 1000) -> ChainReport:
    checked = 0
    prev_hash: str | None = None
    prev_seq: int | None = None
    after = 0
    while True:
        rows = db.scalars(
            select(AuditEvent).where(AuditEvent.seq.is_not(None), AuditEvent.seq > after).order_by(AuditEvent.seq).limit(batch)
        ).all()
        if not rows:
            return ChainReport(ok=True, checked=checked, head=prev_hash)
        for r in rows:
            if prev_hash is not None:
                if r.seq != prev_seq + 1:
                    return ChainReport(False, checked, prev_hash, r.seq, f"rows missing between seq {prev_seq} and {r.seq}")
                if r.prev_hash != prev_hash:
                    return ChainReport(False, checked, prev_hash, r.seq, "prev_hash does not match the previous row")
            expect = compute_hash(r.prev_hash or "", seq=r.seq, created_at=r.created_at, event=r.event, outcome=r.outcome,
                                  user_id=r.user_id, request_id=r.request_id, ip=r.ip, detail=r.detail)
            if expect != r.row_hash:
                return ChainReport(False, checked, prev_hash, r.seq, "row contents were changed after they were written")
            prev_hash, prev_seq, after = r.row_hash, r.seq, r.seq
            checked += 1
