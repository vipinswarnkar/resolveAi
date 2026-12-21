import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.enums import EvidenceCategory

_CATS = {c.value for c in EvidenceCategory}


class ExtractedInfo(BaseModel):
    dates: list[str] = []
    amounts: list[float] = []
    order_ids: list[str] = []
    companies: list[str] = []


class EvidenceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    complaint_id: uuid.UUID
    original_filename: str
    mime_type: str
    file_size: int
    category: str
    extraction_status: str
    extracted_preview: str | None = None
    extracted_info: ExtractedInfo | None = None
    meta: dict[str, Any] | None = None
    created_at: datetime


class EvidenceDetail(EvidenceOut):
    extracted_text: str | None = None


class VaultItem(EvidenceOut):
    complaint_title: str


class EvidenceUpdate(BaseModel):
    category: str

    @field_validator("category")
    @classmethod
    def _c(cls, v: str) -> str:
        if v not in _CATS:
            raise ValueError(f"Unknown category. Allowed: {', '.join(sorted(_CATS))}")
        return v
