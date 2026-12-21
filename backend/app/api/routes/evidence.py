import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Response, UploadFile, status
from fastapi.responses import FileResponse

from app.api.deps import CurrentUser, DbSession
from app.schemas.evidence import EvidenceDetail, EvidenceOut, EvidenceUpdate, VaultItem
from app.services.evidence import EvidenceService

router = APIRouter(tags=["Evidence"])


@router.post(
    "/complaints/{complaint_id}/evidence",
    response_model=EvidenceOut,
    status_code=status.HTTP_201_CREATED,
    summary="Upload an evidence file (PDF, image, text, email export)",
)
def upload_evidence(
    complaint_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    file: Annotated[UploadFile, File(description="Evidence file")],
    category: Annotated[str | None, Form()] = None,
) -> EvidenceOut:
    svc = EvidenceService(db)
    return svc.to_out(svc.upload(user, complaint_id, file, category))


@router.get("/complaints/{complaint_id}/evidence", response_model=list[EvidenceOut],
            summary="List evidence for a complaint")
def list_evidence(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession):
    svc = EvidenceService(db)
    return [svc.to_out(e) for e in svc.list_for_complaint(user, complaint_id)]


@router.get("/evidence", response_model=list[VaultItem], summary="Evidence Vault: all my evidence")
def vault(user: CurrentUser, db: DbSession):
    return EvidenceService(db).vault(user)


@router.get("/evidence/{evidence_id}", response_model=EvidenceDetail,
            summary="Evidence detail with extracted text")
def get_evidence(evidence_id: uuid.UUID, user: CurrentUser, db: DbSession):
    svc = EvidenceService(db)
    return svc.to_out(svc.get(user, evidence_id), detail=True)


@router.patch("/evidence/{evidence_id}", response_model=EvidenceOut, summary="Change category")
def update_evidence(evidence_id: uuid.UUID, data: EvidenceUpdate, user: CurrentUser, db: DbSession):
    svc = EvidenceService(db)
    return svc.to_out(svc.set_category(user, evidence_id, data.category))


@router.post("/evidence/{evidence_id}/reprocess", response_model=EvidenceOut,
             summary="Re-run text extraction")
def reprocess(evidence_id: uuid.UUID, user: CurrentUser, db: DbSession):
    svc = EvidenceService(db)
    return svc.to_out(svc.reprocess(user, evidence_id))


@router.get("/evidence/{evidence_id}/download", summary="Download the original file (owner only)")
def download(evidence_id: uuid.UUID, user: CurrentUser, db: DbSession) -> FileResponse:
    path, ev = EvidenceService(db).file_path(user, evidence_id)
    return FileResponse(
        path, media_type=ev.mime_type, filename=ev.original_filename,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.delete("/evidence/{evidence_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="Delete an evidence file")
def delete_evidence(evidence_id: uuid.UUID, user: CurrentUser, db: DbSession) -> Response:
    EvidenceService(db).delete(user, evidence_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
