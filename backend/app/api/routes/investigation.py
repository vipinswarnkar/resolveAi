import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.investigation import (
    AnswersRequest,
    EventsOut,
    InvestigationEventOut,
    InvestigationOut,
)
from app.services.investigation import InvestigationService

router = APIRouter(prefix="/complaints/{complaint_id}", tags=["Investigation"])


@router.post("/investigate", response_model=InvestigationOut, status_code=status.HTTP_202_ACCEPTED,
             summary="Start the multi-agent investigation")
def investigate(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession) -> InvestigationOut:
    return InvestigationOut.model_validate(InvestigationService(db).start(user, complaint_id))


@router.get("/investigation", response_model=InvestigationOut,
            summary="Latest investigation with agent results, executions and sources")
def get_investigation(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession) -> InvestigationOut:
    return InvestigationOut.model_validate(InvestigationService(db).latest(user, complaint_id))


@router.get("/investigation/events", response_model=EventsOut,
            summary="Real workflow events (poll with ?after=<last_event_id>)")
def investigation_events(
    complaint_id: uuid.UUID, user: CurrentUser, db: DbSession,
    after: Annotated[int, Query(ge=0)] = 0,
) -> EventsOut:
    inv, rows = InvestigationService(db).events(user, complaint_id, after)
    return EventsOut(
        investigation_id=inv.id, workflow_status=inv.workflow_status, current_agent=inv.current_agent,
        events=[InvestigationEventOut.model_validate(r) for r in rows],
        last_event_id=rows[-1].id if rows else after,
    )


@router.post("/investigation/cancel", response_model=InvestigationOut, status_code=status.HTTP_202_ACCEPTED,
             summary="Cancel the investigation (paused runs end now; running ones stop at the next step)")
def cancel_investigation(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession) -> InvestigationOut:
    return InvestigationOut.model_validate(InvestigationService(db).cancel(user, complaint_id))


@router.post("/investigation/resume", response_model=InvestigationOut, status_code=status.HTTP_202_ACCEPTED,
             summary="Resume a failed investigation from its last checkpoint")
def resume_investigation(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession) -> InvestigationOut:
    return InvestigationOut.model_validate(InvestigationService(db).resume(user, complaint_id))


@router.post("/investigation/answers", response_model=InvestigationOut,
             summary="Provide missing information and resume the investigation")
def answer_questions(complaint_id: uuid.UUID, data: AnswersRequest, user: CurrentUser,
                     db: DbSession) -> InvestigationOut:
    return InvestigationOut.model_validate(InvestigationService(db).answer(user, complaint_id, data.answers))
