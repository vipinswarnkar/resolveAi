import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk, utcnow
from app.models.enums import WorkflowStatus


class Investigation(UUIDPk, Timestamps, Base):
    __tablename__ = "investigations"

    complaint_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("complaints.id", ondelete="CASCADE"), index=True, nullable=False
    )
    workflow_status: Mapped[str] = mapped_column(
        String(30), default=WorkflowStatus.PENDING.value, nullable=False
    )
    current_agent: Mapped[str | None] = mapped_column(String(50))
    is_simulated: Mapped[bool] = mapped_column(default=True, nullable=False)
    intake_result: Mapped[dict | None] = mapped_column(JSON)
    evidence_result: Mapped[dict | None] = mapped_column(JSON)
    policy_result: Mapped[dict | None] = mapped_column(JSON)
    rights_result: Mapped[dict | None] = mapped_column(JSON)
    eligibility_result: Mapped[dict | None] = mapped_column(JSON)
    final_result: Mapped[dict | None] = mapped_column(JSON)
    missing_information: Mapped[list | None] = mapped_column(JSON)
    user_answers: Mapped[dict | None] = mapped_column(JSON)
    error_message: Mapped[str | None] = mapped_column(Text)

    complaint = relationship("Complaint", back_populates="investigations")
    sources = relationship(
        "ResearchSource", back_populates="investigation", cascade="all, delete-orphan",
        passive_deletes=True,
    )
    executions = relationship(
        "AgentExecution", back_populates="investigation", cascade="all, delete-orphan",
        passive_deletes=True, order_by="AgentExecution.started_at",
    )
    events = relationship(
        "InvestigationEvent", back_populates="investigation", cascade="all, delete-orphan",
        passive_deletes=True, order_by="InvestigationEvent.id",
    )


class ResearchSource(UUIDPk, Base):
    __tablename__ = "research_sources"

    investigation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("investigations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    url: Mapped[str | None] = mapped_column(String(600))
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)  # policy | legal | portal
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    extracted_content: Mapped[str | None] = mapped_column(Text)
    relevance_score: Mapped[float | None] = mapped_column(Float)
    verification_status: Mapped[str] = mapped_column(String(30), default="ai_generated")

    investigation = relationship("Investigation", back_populates="sources")


class AgentExecution(UUIDPk, Base):
    __tablename__ = "agent_executions"

    investigation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("investigations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    agent_name: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    input_summary: Mapped[str | None] = mapped_column(Text)
    output_summary: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Provider usage for this attempt (see app/integrations/usage.py). No prompt or response text is stored.
    llm_provider: Mapped[str | None] = mapped_column(String(30))
    llm_model: Mapped[str | None] = mapped_column(String(100))
    llm_calls: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    llm_failed_calls: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    cost_usd: Mapped[float | None] = mapped_column(Float)  # estimate; NULL = unknown (prices not configured)
    llm_latency_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)

    investigation = relationship("Investigation", back_populates="executions")


class InvestigationEvent(Base):
    """Append-only workflow event log. The frontend polls this; nothing is simulated client-side."""

    __tablename__ = "investigation_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("investigations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    agent_name: Mapped[str | None] = mapped_column(String(50))
    message: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    investigation = relationship("Investigation", back_populates="events")
