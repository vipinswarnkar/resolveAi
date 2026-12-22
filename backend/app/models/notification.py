import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPk, utcnow


class EmailToken(UUIDPk, Base):
    """One-time token for email verification or password reset. Only the SHA-256 of the token is stored."""

    __tablename__ = "email_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    purpose: Mapped[str] = mapped_column(String(30), nullable=False)  # verify_email | reset_password
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class EmailDelivery(UUIDPk, Base):
    """Delivery log. Holds no message body, no token and no full address (``to_masked`` only)."""

    __tablename__ = "email_deliveries"
    __table_args__ = (Index("ix_email_deliveries_to_hash_created", "to_hash", "created_at"),)

    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True)
    template: Mapped[str] = mapped_column(String(40), nullable=False)
    to_masked: Mapped[str] = mapped_column(String(120), nullable=False)
    to_hash: Mapped[str] = mapped_column(String(64), nullable=False)     # sha256(lowercased address): rate limiting only
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    # queued | retrying | sent | failed | skipped | rate_limited
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(200))               # exception type / short reason only
    provider: Mapped[str | None] = mapped_column(String(30))
    dedupe_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    context: Mapped[dict | None] = mapped_column(JSON)  # template variables; never a secret
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
