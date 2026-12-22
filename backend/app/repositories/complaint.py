import uuid

from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.orm import Session

from app.models.enums import ACTIVE_STATUSES
from app.models import Complaint, ComplaintEvent


class ComplaintRepository:
    """All queries are scoped by user_id: a user can never reach another user's rows."""

    def __init__(self, db: Session):
        self.db = db

    def get_owned(self, user_id: uuid.UUID, complaint_id: uuid.UUID) -> Complaint | None:
        return self.db.scalar(
            select(Complaint).where(Complaint.id == complaint_id, Complaint.user_id == user_id)
        )

    def list_owned(
        self, user_id: uuid.UUID, *, q: str | None, status: str | None, category: str | None,
        sort: str, order: str, page: int, page_size: int,
    ) -> tuple[list[Complaint], int]:
        stmt = select(Complaint).where(Complaint.user_id == user_id)
        if q:
            like = f"%{q.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Complaint.title).like(like),
                    func.lower(Complaint.company_name).like(like),
                    func.lower(Complaint.description).like(like),
                )
            )
        if status:
            # "active" = every open status (what the dashboard counts); a comma list selects several statuses
            wanted: set[str] = set()
            for part in (x.strip() for x in status.split(",") if x.strip()):
                wanted |= {s.value for s in ACTIVE_STATUSES} if part == "active" else {part}
            stmt = stmt.where(Complaint.status.in_(wanted))
        if category:
            stmt = stmt.where(Complaint.category == category)
        total = self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        col = getattr(Complaint, sort)
        stmt = stmt.order_by(asc(col) if order == "asc" else desc(col)).offset(
            (page - 1) * page_size
        ).limit(page_size)
        return list(self.db.scalars(stmt)), total

    def add(self, c: Complaint) -> Complaint:
        self.db.add(c)
        self.db.flush()
        return c

    def delete(self, c: Complaint) -> None:
        self.db.delete(c)

    def timeline(self, complaint_id: uuid.UUID) -> list[ComplaintEvent]:
        return list(
            self.db.scalars(
                select(ComplaintEvent)
                .where(ComplaintEvent.complaint_id == complaint_id)
                .order_by(ComplaintEvent.created_at.asc(), ComplaintEvent.id)
            )
        )
