import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.paging import PagingParams, paginate
from app.core import audit
from app.schemas.draft import ApproveDraftRequest, DraftEditRequest, DraftGenerateRequest, DraftOut
from app.schemas.investigation import ApprovalOut
from app.services import export
from app.services.drafts import DraftService
from app.services.investigation import InvestigationService

router = APIRouter(prefix="/complaints/{complaint_id}", tags=["Drafting"])


@router.post("/draft", response_model=DraftOut, status_code=status.HTTP_201_CREATED,
             summary="Generate (or regenerate) a draft as a new version")
def generate_draft(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession,
                   data: DraftGenerateRequest | None = None) -> DraftOut:
    return DraftOut.model_validate(
        DraftService(db).generate(user, complaint_id, data or DraftGenerateRequest()))


@router.get("/draft", response_model=DraftOut, summary="Latest draft version")
def latest_draft(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession) -> DraftOut:
    return DraftOut.model_validate(DraftService(db).latest(user, complaint_id))


@router.get("/drafts", response_model=list[DraftOut], summary="All draft versions")
def list_drafts(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession, paging: PagingParams, response: Response):
    return [DraftOut.model_validate(d) for d in paginate(DraftService(db).list(user, complaint_id), paging, response)]


@router.patch("/draft", response_model=DraftOut,
              summary="Save your edits as a new version (re-validated)")
def edit_draft(complaint_id: uuid.UUID, data: DraftEditRequest, user: CurrentUser,
               db: DbSession) -> DraftOut:
    return DraftOut.model_validate(DraftService(db).edit(user, complaint_id, data))


@router.post("/approve-draft", response_model=ApprovalOut,
             summary="Approve a draft (human-in-the-loop gate) and prepare the filing package")
def approve_draft(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession,
                  data: ApproveDraftRequest | None = None) -> ApprovalOut:
    draft, inv = InvestigationService(db).approve(user, complaint_id, data.draft_id if data else None)
    audit.record("draft_approved", user_id=user.id, detail={"complaint_id": str(complaint_id), "draft_id": str(draft.id)})
    return ApprovalOut(draft=DraftOut.model_validate(draft), workflow_status=inv.workflow_status)


@router.get("/draft/export", summary="Download a draft as .txt or .pdf")
def export_draft(
    complaint_id: uuid.UUID, user: CurrentUser, db: DbSession,
    format: Annotated[str, Query(pattern="^(txt|pdf)$")] = "pdf",
    version: Annotated[int | None, Query(ge=1)] = None,
) -> Response:
    svc = DraftService(db)
    drafts = svc.list(user, complaint_id)
    draft = next((d for d in drafts if d.version == version), None) if version else (drafts[0] if drafts else None)
    if draft is None:
        from app.core.errors import NotFoundError
        raise NotFoundError("Draft not found")
    data, mime, name = export.export(draft, format)
    return Response(content=data, media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="{name}"',
                             "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})
