import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.paging import PagingParams, paginate
from app.api.deps import CurrentUser, DbSession
from app.models.enums import ComplaintStatus
from app.schemas.complaint import (
    ComplaintCreate,
    ComplaintEventOut,
    ComplaintListItem,
    ComplaintOut,
    ComplaintUpdate,
    Page,
    SortField,
)
from app.services.complaints import ComplaintService
from app.services.evidence import EvidenceService

router = APIRouter(prefix="/complaints", tags=["Complaints"])


@router.post("", response_model=ComplaintOut, status_code=status.HTTP_201_CREATED,
             summary="Create a complaint")
def create_complaint(data: ComplaintCreate, user: CurrentUser, db: DbSession) -> ComplaintOut:
    return ComplaintOut.model_validate(ComplaintService(db).create(user, data))


@router.get("", response_model=Page, summary="List my complaints (search, filter, sort, paginate)")
def list_complaints(
    user: CurrentUser,
    db: DbSession,
    q: str | None = Query(default=None, max_length=100, description="Search title/company/description"),
    status_filter: Annotated[str | None, Query(alias="status", max_length=200, description="A status, a comma-separated list, or `active` (every open status)")] = None,
    category: str | None = None,
    sort: SortField = "created_at",
    order: Annotated[str, Query(pattern="^(asc|desc)$")] = "desc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page:
    items, total = ComplaintService(db).list(
        user, q=q, status=status_filter, category=category, sort=sort, order=order,
        page=page, page_size=page_size,
    )
    return Page(
        items=[ComplaintListItem.model_validate(c) for c in items],
        total=total, page=page, page_size=page_size,
    )


@router.get("/{complaint_id}", response_model=ComplaintOut, summary="Get a complaint")
def get_complaint(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession) -> ComplaintOut:
    return ComplaintOut.model_validate(ComplaintService(db).get(user, complaint_id))


@router.patch("/{complaint_id}", response_model=ComplaintOut, summary="Update a complaint")
def update_complaint(
    complaint_id: uuid.UUID, data: ComplaintUpdate, user: CurrentUser, db: DbSession
) -> ComplaintOut:
    return ComplaintOut.model_validate(ComplaintService(db).update(user, complaint_id, data))


@router.delete("/{complaint_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Delete a complaint and its evidence")
def delete_complaint(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    ComplaintService(db).delete(user, complaint_id, EvidenceService(db))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{complaint_id}/timeline", response_model=list[ComplaintEventOut],
            summary="Complaint timeline")
def timeline(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession, paging: PagingParams, response: Response,
             event_type: Annotated[str | None, Query(max_length=50)] = None):
    events = ComplaintService(db).timeline(user, complaint_id)
    if event_type:
        events = [e for e in events if e.event_type == event_type]
    return [ComplaintEventOut.model_validate(e) for e in paginate(events, paging, response)]


_ = ComplaintStatus  # re-exported for OpenAPI enum documentation
