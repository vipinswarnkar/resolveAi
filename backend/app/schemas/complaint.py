import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import ComplaintCategory, ComplaintStatus

_CATEGORIES = {c.value for c in ComplaintCategory}
MANUAL_STATUSES = {ComplaintStatus.RESOLVED.value, ComplaintStatus.CLOSED.value}


def _check_category(v: str | None) -> str | None:
    if v is not None and v not in _CATEGORIES:
        raise ValueError(f"Unknown category. Allowed: {', '.join(sorted(_CATEGORIES))}")
    return v


class _ComplaintFields(BaseModel):
    @field_validator("transaction_date", "prior_contact_date", check_fields=False)
    @classmethod
    def _not_future(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            raise ValueError("Date cannot be in the future")
        return v


class ComplaintCreate(_ComplaintFields):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=8000)
    company_name: str = Field(min_length=1, max_length=200)
    product_or_service: str | None = Field(default=None, max_length=200)
    order_reference: str | None = Field(default=None, max_length=100)
    category: str = "other"
    transaction_amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    transaction_date: date | None = None
    desired_resolution: str | None = Field(default=None, max_length=2000)
    prior_contact_date: date | None = None
    prior_contact_summary: str | None = Field(default=None, max_length=2000)
    consumer_phone: str | None = Field(default=None, max_length=20)
    consumer_address: str | None = Field(default=None, max_length=500)

    @field_validator("category")
    @classmethod
    def _cat(cls, v):
        return _check_category(v)


class ComplaintUpdate(_ComplaintFields):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, min_length=10, max_length=8000)
    company_name: str | None = Field(default=None, min_length=1, max_length=200)
    product_or_service: str | None = Field(default=None, max_length=200)
    order_reference: str | None = Field(default=None, max_length=100)
    category: str | None = None
    transaction_amount: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    transaction_date: date | None = None
    desired_resolution: str | None = Field(default=None, max_length=2000)
    prior_contact_date: date | None = None
    prior_contact_summary: str | None = Field(default=None, max_length=2000)
    consumer_phone: str | None = Field(default=None, max_length=20)
    consumer_address: str | None = Field(default=None, max_length=500)
    status: str | None = None

    @field_validator("category")
    @classmethod
    def _cat(cls, v):
        return _check_category(v)

    @field_validator("status")
    @classmethod
    def _status(cls, v: str | None) -> str | None:
        if v is not None and v not in MANUAL_STATUSES:
            raise ValueError("Status can only be set manually to 'resolved' or 'closed'")
        return v


class ComplaintOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    description: str
    company_name: str
    product_or_service: str | None
    order_reference: str | None
    category: str
    transaction_amount: Decimal | None
    transaction_date: date | None
    desired_resolution: str | None
    prior_contact_date: date | None
    prior_contact_summary: str | None
    consumer_phone: str | None
    consumer_address: str | None
    status: str
    created_at: datetime
    updated_at: datetime


class ComplaintListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    company_name: str
    category: str
    transaction_amount: Decimal | None
    status: str
    created_at: datetime
    updated_at: datetime


class Page(BaseModel):
    items: list[ComplaintListItem]
    total: int
    page: int
    page_size: int


class ComplaintEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    event_type: str
    description: str
    meta: dict[str, Any] | None = None
    created_at: datetime


SortField = Literal["created_at", "updated_at", "transaction_amount", "title", "company_name"]
