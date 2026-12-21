import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import Channel, FollowUpKind, SubmissionStatus

_CHANNELS = {c.value for c in Channel}
_STATUSES = {s.value for s in SubmissionStatus}


class SubmissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    complaint_id: uuid.UUID
    channel: str
    reference_number: str | None
    submission_date: date | None
    status: str
    notes: str | None
    company_response: str | None
    is_simulated: bool
    preparation: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime


class SubmissionRecord(BaseModel):
    """The user reports that they filed on the official channel."""

    channel: str | None = None
    reference_number: str = Field(min_length=2, max_length=100)
    submission_date: date
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("channel")
    @classmethod
    def _ch(cls, v):
        if v is not None and v not in _CHANNELS:
            raise ValueError(f"Unknown channel. Allowed: {', '.join(sorted(_CHANNELS))}")
        return v

    @field_validator("submission_date")
    @classmethod
    def _d(cls, v: date) -> date:
        if v > date.today():
            raise ValueError("Submission date cannot be in the future")
        return v


class SubmissionUpdate(BaseModel):
    status: str | None = None
    reference_number: str | None = Field(default=None, min_length=2, max_length=100)
    notes: str | None = Field(default=None, max_length=2000)
    company_response: str | None = Field(default=None, max_length=5000)

    @field_validator("status")
    @classmethod
    def _s(cls, v):
        if v is not None and v not in _STATUSES - {"prepared", "submitted"}:
            raise ValueError("Invalid status for an update")
        return v


class FollowUpCreate(BaseModel):
    kind: str = FollowUpKind.NOTE.value
    note: str = Field(min_length=1, max_length=2000)
    due_date: date | None = None

    @field_validator("kind")
    @classmethod
    def _k(cls, v):
        if v not in {k.value for k in FollowUpKind}:
            raise ValueError("Unknown follow-up kind")
        return v


class FollowUpUpdate(BaseModel):
    completed: bool


class FollowUpOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    complaint_id: uuid.UUID
    kind: str
    note: str
    due_date: date | None
    completed: bool
    created_at: datetime


class TrackerOut(BaseModel):
    stage: Literal["not_started", "investigating", "needs_info", "awaiting_approval",
                   "ready_to_file", "filed", "company_responded", "escalated", "resolved"]
    channel: str | None
    reference_number: str | None
    submission_date: date | None
    submission_status: str | None
    company_response: str | None
    is_simulated: bool
    follow_ups: list[FollowUpOut]
    next_action: str
    escalation_recommendation: str | None
