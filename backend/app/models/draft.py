import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, UUIDPk, utcnow


class ComplaintDraft(UUIDPk, Base):
    __tablename__ = "complaint_drafts"
    __table_args__ = (UniqueConstraint("complaint_id", "version", name="uq_draft_version"),)

    complaint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("complaints.id", ondelete="CASCADE"), index=True, nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    draft_type: Mapped[str] = mapped_column(String(30), default="company_complaint")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    origin: Mapped[str] = mapped_column(String(20), default="ai")  # ai | user_edit
    validation_status: Mapped[str] = mapped_column(String(20), default="pending")
    validation_warnings: Mapped[list | None] = mapped_column(JSON)
    references: Mapped[dict | None] = mapped_column(JSON)  # evidence/policy/legal refs
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    complaint = relationship("Complaint", back_populates="drafts")
