import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.draft import DraftOut


class AgentExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    agent_name: str
    status: str
    attempt: int
    input_summary: str | None
    output_summary: str | None
    error_message: str | None
    started_at: datetime
    completed_at: datetime | None
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # estimate from configured prices; null = unknown


class ResearchSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    url: str | None
    source_type: str
    retrieved_at: datetime
    extracted_content: str | None
    relevance_score: float | None
    verification_status: str


class InvestigationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    complaint_id: uuid.UUID
    workflow_status: str
    current_agent: str | None
    is_simulated: bool
    intake_result: dict[str, Any] | None
    evidence_result: dict[str, Any] | None
    policy_result: dict[str, Any] | None
    rights_result: dict[str, Any] | None
    eligibility_result: dict[str, Any] | None
    final_result: dict[str, Any] | None
    missing_information: list[dict[str, Any]] | None
    error_message: str | None
    cancel_requested_at: datetime | None = None
    resume_count: int = 0
    executions: list[AgentExecutionOut] = []
    sources: list[ResearchSourceOut] = []
    created_at: datetime
    updated_at: datetime


class InvestigationEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event_type: str
    agent_name: str | None
    message: str
    payload: dict[str, Any] | None
    created_at: datetime


class EventsOut(BaseModel):
    investigation_id: uuid.UUID
    workflow_status: str
    current_agent: str | None
    events: list[InvestigationEventOut]
    last_event_id: int


class AnswersRequest(BaseModel):
    answers: dict[str, str] = Field(min_length=1)


class ApprovalOut(BaseModel):
    draft: DraftOut
    workflow_status: str
