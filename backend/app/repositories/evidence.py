import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Complaint, Evidence


class EvidenceRepository:
    def __init__(self, db: Session):
        self.db = db

    def get_owned(self, user_id: uuid.UUID, evidence_id: uuid.UUID) -> Evidence | None:
        return self.db.scalar(
            select(Evidence)
            .join(Complaint, Complaint.id == Evidence.complaint_id)
            .where(Evidence.id == evidence_id, Complaint.user_id == user_id)
        )

    def list_for_complaint(self, complaint_id: uuid.UUID) -> list[Evidence]:
        return list(
            self.db.scalars(
                select(Evidence)
                .where(Evidence.complaint_id == complaint_id)
                .order_by(Evidence.created_at.desc())
            )
        )

    def list_for_user(
        self, user_id: uuid.UUID, *, q: str | None = None, category: str | None = None,
        extraction_status: str | None = None, limit: int | None = None, offset: int = 0,
    ) -> tuple[list[tuple[Evidence, str]], int]:
        """The user's evidence, newest first, filtered and sliced in SQL. Returns (rows, total before slicing)."""
        conds = [Complaint.user_id == user_id]
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            conds.append(or_(Evidence.original_filename.ilike(like, escape="\\"), Complaint.title.ilike(like, escape="\\")))
        if category:
            conds.append(Evidence.category == category)
        if extraction_status:
            conds.append(Evidence.extraction_status == extraction_status)
        total = self.db.scalar(
            select(func.count()).select_from(Evidence).join(Complaint, Complaint.id == Evidence.complaint_id).where(*conds)
        ) or 0
        stmt = (select(Evidence, Complaint.title).join(Complaint, Complaint.id == Evidence.complaint_id)
                .where(*conds).order_by(Evidence.created_at.desc(), Evidence.id).offset(offset))
        if limit is not None:
            stmt = stmt.limit(limit)
        return [(e, t) for e, t in self.db.execute(stmt).all()], int(total)

    def storage_paths_for_user(self, user_id: uuid.UUID) -> list[str]:
        return list(
            self.db.scalars(
                select(Evidence.storage_path)
                .join(Complaint, Complaint.id == Evidence.complaint_id)
                .where(Complaint.user_id == user_id)
            )
        )
