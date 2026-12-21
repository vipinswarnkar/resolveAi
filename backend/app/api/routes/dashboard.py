from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.services.dashboard import DashboardSummary, build_summary

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("/summary", response_model=DashboardSummary, summary="Dashboard statistics from the database")
def summary(user: CurrentUser, db: DbSession) -> DashboardSummary:
    return build_summary(db, user)
