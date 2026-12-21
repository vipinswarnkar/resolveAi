import uuid

from sqlalchemy import select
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

    def list_for_user(self, user_id: uuid.UUID) -> list[tuple[Evidence, str]]:
        rows = self.db.execute(
            select(Evidence, Complaint.title)
            .join(Complaint, Complaint.id == Evidence.complaint_id)
            .where(Complaint.user_id == user_id)
            .order_by(Evidence.created_at.desc())
        ).all()
        return [(e, t) for e, t in rows]

    def storage_paths_for_user(self, user_id: uuid.UUID) -> list[str]:
        return list(
            self.db.scalars(
                select(Evidence.storage_path)
                .join(Complaint, Complaint.id == Evidence.complaint_id)
                .where(Complaint.user_id == user_id)
            )
        )
