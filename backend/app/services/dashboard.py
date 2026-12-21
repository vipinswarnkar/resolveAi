from datetime import date

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Complaint, ComplaintEvent, FollowUp, User
from app.models.enums import ACTIVE_STATUSES, ComplaintStatus


class StatusCount(BaseModel):
    status: str
    count: int


class RecentActivity(BaseModel):
    complaint_id: str
    complaint_title: str
    event_type: str
    description: str
    created_at: str


class DashboardSummary(BaseModel):
    total_complaints: int
    active_complaints: int
    awaiting_approval: int
    resolved_complaints: int
    pending_follow_ups: int
    overdue_follow_ups: int
    status_distribution: list[StatusCount]
    recent_activity: list[RecentActivity]


def build_summary(db: Session, user: User) -> DashboardSummary:
    rows = db.execute(
        select(Complaint.status, func.count())
        .where(Complaint.user_id == user.id)
        .group_by(Complaint.status)
    ).all()
    counts = {s: n for s, n in rows}
    active_values = {s.value for s in ACTIVE_STATUSES}

    pending = db.scalar(
        select(func.count())
        .select_from(FollowUp)
        .join(Complaint, Complaint.id == FollowUp.complaint_id)
        .where(Complaint.user_id == user.id, FollowUp.completed.is_(False),
               FollowUp.kind == "reminder")
    ) or 0
    overdue = db.scalar(
        select(func.count())
        .select_from(FollowUp)
        .join(Complaint, Complaint.id == FollowUp.complaint_id)
        .where(Complaint.user_id == user.id, FollowUp.completed.is_(False),
               FollowUp.kind == "reminder", FollowUp.due_date < date.today())
    ) or 0

    events = db.execute(
        select(ComplaintEvent, Complaint.title)
        .join(Complaint, Complaint.id == ComplaintEvent.complaint_id)
        .where(Complaint.user_id == user.id)
        .order_by(ComplaintEvent.created_at.desc())
        .limit(10)
    ).all()

    return DashboardSummary(
        total_complaints=sum(counts.values()),
        active_complaints=sum(n for s, n in counts.items() if s in active_values),
        awaiting_approval=counts.get(ComplaintStatus.AWAITING_APPROVAL.value, 0),
        resolved_complaints=counts.get(ComplaintStatus.RESOLVED.value, 0),
        pending_follow_ups=pending,
        overdue_follow_ups=overdue,
        status_distribution=[StatusCount(status=s, count=n) for s, n in sorted(counts.items())],
        recent_activity=[
            RecentActivity(
                complaint_id=str(e.complaint_id), complaint_title=title, event_type=e.event_type,
                description=e.description, created_at=e.created_at.isoformat(),
            )
            for e, title in events
        ],
    )
