import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk, utcnow
from app.models.enums import ComplaintStatus


class Complaint(UUIDPk, Timestamps, Base):
    __tablename__ = "complaints"
    __table_args__ = (
        Index("ix_complaints_user_status", "user_id", "status"),
        Index("ix_complaints_user_updated", "user_id", "updated_at"),  # default list order
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    product_or_service: Mapped[str | None] = mapped_column(String(200))
    order_reference: Mapped[str | None] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="other")
    transaction_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    transaction_date: Mapped[date | None] = mapped_column(Date)
    desired_resolution: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=ComplaintStatus.DRAFT.value, index=True
    )
    # Contact details the user chooses to put on the complaint (kept minimal).
    prior_contact_date: Mapped[date | None] = mapped_column(Date)
    prior_contact_summary: Mapped[str | None] = mapped_column(Text)
    consumer_phone: Mapped[str | None] = mapped_column(String(20))
    consumer_address: Mapped[str | None] = mapped_column(Text)

    user = relationship("User", back_populates="complaints")
    evidence = relationship(
        "Evidence", back_populates="complaint", cascade="all, delete-orphan", passive_deletes=True
    )
    investigations = relationship(
        "Investigation",
        back_populates="complaint",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Investigation.created_at",
    )
    drafts = relationship(
        "ComplaintDraft",
        back_populates="complaint",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ComplaintDraft.version",
    )
    submissions = relationship(
        "Submission", back_populates="complaint", cascade="all, delete-orphan", passive_deletes=True
    )
    events = relationship(
        "ComplaintEvent",
        back_populates="complaint",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ComplaintEvent.created_at",
    )
    follow_ups = relationship(
        "FollowUp", back_populates="complaint", cascade="all, delete-orphan", passive_deletes=True
    )


class ComplaintEvent(UUIDPk, Base):
    __tablename__ = "complaint_events"
    __table_args__ = (Index("ix_complaint_events_complaint_created", "complaint_id", "created_at"),)

    complaint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("complaints.id", ondelete="CASCADE"), index=True, nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    meta: Mapped[dict | None] = mapped_column("metadata", JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    complaint = relationship("Complaint", back_populates="events")


class FollowUp(UUIDPk, Base):
    __tablename__ = "follow_ups"
    __table_args__ = (Index("ix_follow_ups_open_due", "completed", "due_date"),)  # reminder scan

    complaint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("complaints.id", ondelete="CASCADE"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date)
    completed: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    complaint = relationship("Complaint", back_populates="follow_ups")


class Submission(UUIDPk, Timestamps, Base):
    __tablename__ = "submissions"

    complaint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("complaints.id", ondelete="CASCADE"), index=True, nullable=False
    )
    channel: Mapped[str] = mapped_column(String(30), nullable=False)
    reference_number: Mapped[str | None] = mapped_column(String(100))
    submission_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="prepared")
    notes: Mapped[str | None] = mapped_column(Text)
    company_response: Mapped[str | None] = mapped_column(Text)
    is_simulated: Mapped[bool] = mapped_column(default=False, nullable=False)
    preparation: Mapped[dict | None] = mapped_column(JSON)  # checklist, portal URL, field values
    revision: Mapped[int] = mapped_column(Integer, default=1)

    complaint = relationship("Complaint", back_populates="submissions")
