import uuid

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.paging import PagingParams, paginate
from app.schemas.submission import (
    FollowUpCreate,
    FollowUpOut,
    FollowUpUpdate,
    SubmissionOut,
    SubmissionRecord,
    SubmissionUpdate,
    TrackerOut,
)
from app.services.submissions import SubmissionService

router = APIRouter(prefix="/complaints/{complaint_id}", tags=["Submission and tracking"])


@router.post("/submission", response_model=SubmissionOut, status_code=status.HTTP_201_CREATED,
             summary="Record that you filed on the official channel (reference number + date)")
def record_submission(complaint_id: uuid.UUID, data: SubmissionRecord, user: CurrentUser, db: DbSession):
    return SubmissionOut.model_validate(SubmissionService(db).record(user, complaint_id, data))


@router.get("/submission", response_model=SubmissionOut,
            summary="Latest submission, including the guided filing package")
def get_submission(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return SubmissionOut.model_validate(SubmissionService(db).latest(user, complaint_id))


@router.get("/submissions", response_model=list[SubmissionOut], summary="Submission history")
def list_submissions(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession, paging: PagingParams,
                     response: Response):
    return [SubmissionOut.model_validate(s) for s in
            paginate(SubmissionService(db).list(user, complaint_id), paging, response)]


@router.patch("/submission", response_model=SubmissionOut,
              summary="Update status, reference number, notes or record the company's response")
def update_submission(complaint_id: uuid.UUID, data: SubmissionUpdate, user: CurrentUser, db: DbSession):
    return SubmissionOut.model_validate(SubmissionService(db).update(user, complaint_id, data))


@router.post("/submission/simulate", response_model=SubmissionOut,
             summary="MOCK_MODE only: simulate filing (clearly labelled; nothing is filed)")
def simulate_submission(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return SubmissionOut.model_validate(SubmissionService(db).simulate(user, complaint_id))


@router.post("/follow-ups", response_model=FollowUpOut, status_code=status.HTTP_201_CREATED,
             summary="Add a follow-up, reminder, company response or escalation note")
def add_follow_up(complaint_id: uuid.UUID, data: FollowUpCreate, user: CurrentUser, db: DbSession):
    return FollowUpOut.model_validate(SubmissionService(db).add_follow_up(user, complaint_id, data))


@router.get("/follow-ups", response_model=list[FollowUpOut], summary="Follow-up history")
def list_follow_ups(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession, paging: PagingParams,
                    response: Response, completed: bool | None = None):
    items = SubmissionService(db).list_follow_ups(user, complaint_id)
    if completed is not None:
        items = [f for f in items if f.completed == completed]
    return [FollowUpOut.model_validate(f) for f in paginate(items, paging, response)]


@router.patch("/follow-ups/{follow_up_id}", response_model=FollowUpOut,
              summary="Mark a follow-up done / not done")
def update_follow_up(complaint_id: uuid.UUID, follow_up_id: uuid.UUID, data: FollowUpUpdate,
                     user: CurrentUser, db: DbSession):
    return FollowUpOut.model_validate(
        SubmissionService(db).complete_follow_up(user, complaint_id, follow_up_id, data.completed))


@router.get("/tracker", response_model=TrackerOut,
            summary="Resolution tracker: stage, reference, response and next recommended action")
def tracker(complaint_id: uuid.UUID, user: CurrentUser, db: DbSession):
    return SubmissionService(db).tracker(user, complaint_id)
