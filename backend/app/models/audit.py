import uuid
from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPk, utcnow


class AuditEvent(UUIDPk, Base):
    """Security-relevant events. ``user_id`` is deliberately NOT a foreign key: the record outlives account deletion.

    Holds no passwords, tokens, document text or full IP addresses (``ip`` is truncated).
    """

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_user_created", "user_id", "created_at"),)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)
    event: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(10), nullable=False, default="ok")  # ok | denied | error
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(45))
    detail: Mapped[dict | None] = mapped_column(JSON)
    # Tamper-evidence: each row commits to the previous one (see app/core/audit_chain.py). NULL on rows written before
    # the chain existed.
    seq: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64))
    row_hash: Mapped[str | None] = mapped_column(String(64))
