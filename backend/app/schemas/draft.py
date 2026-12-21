import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.agents.drafting import DRAFT_TYPES


class DraftOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    complaint_id: uuid.UUID
    version: int
    draft_type: str
    content: str
    origin: str
    validation_status: str
    validation_warnings: list[str] | None = None
    references: dict[str, Any] | None = None
    approved_at: datetime | None = None
    created_at: datetime


class DraftGenerateRequest(BaseModel):
    draft_type: str | None = None
    revision_note: str | None = Field(default=None, max_length=1000)

    @field_validator("draft_type")
    @classmethod
    def _t(cls, v: str | None) -> str | None:
        if v is not None and v not in DRAFT_TYPES:
            raise ValueError(f"Unknown draft type. Allowed: {', '.join(sorted(DRAFT_TYPES))}")
        return v


class DraftEditRequest(BaseModel):
    content: str = Field(min_length=50, max_length=30000)


class ApproveDraftRequest(BaseModel):
    draft_id: uuid.UUID | None = None
