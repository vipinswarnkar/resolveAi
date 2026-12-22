import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.db.base import Base, UUIDPk, utcnow
from app.models.enums import EvidenceCategory, ExtractionStatus


class Evidence(UUIDPk, Base):
    __tablename__ = "evidence"
    __table_args__ = (Index("ix_evidence_extraction_status", "extraction_status"),)  # stuck-extraction recovery

    complaint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("complaints.id", ondelete="CASCADE"), index=True, nullable=False
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(String(30), default=EvidenceCategory.OTHER.value)
    extraction_status: Mapped[str] = mapped_column(
        String(20), default=ExtractionStatus.PENDING.value, nullable=False
    )
    extracted_text: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict | None] = mapped_column("metadata", JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    complaint = relationship("Complaint", back_populates="evidence")

    @validates("meta")
    def _keep_security(self, _key: str, value):
        """Extraction rewrites ``meta`` wholesale; the upload-time scan result must survive every rewrite."""
        old = self.__dict__.get("meta")
        if isinstance(value, dict) and isinstance(old, dict) and "security" in old and "security" not in value:
            value = {**value, "security": old["security"]}
        return value
