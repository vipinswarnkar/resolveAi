from __future__ import annotations

import logging
import uuid

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, WorkflowStateError
from app.models import Complaint, User
from app.models.enums import ComplaintStatus
from app.repositories.complaint import ComplaintRepository
from app.schemas.complaint import ComplaintCreate, ComplaintUpdate
from app.services.events import record_event

logger = logging.getLogger("resolveai.complaints")


class ComplaintService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = ComplaintRepository(db)

    def get(self, user: User, complaint_id: uuid.UUID) -> Complaint:
        c = self.repo.get_owned(user.id, complaint_id)
        if c is None:  # 404 (not 403): do not reveal that another user's id exists
            raise NotFoundError("Complaint not found")
        return c

    def create(self, user: User, data: ComplaintCreate) -> Complaint:
        from app.services import demo

        demo.enforce_complaint_limit(self.db, user)
        c = Complaint(user_id=user.id, **data.model_dump(), status=ComplaintStatus.DRAFT.value)
        self.repo.add(c)
        record_event(self.db, c.id, "complaint_created", "Complaint created")
        self.db.commit()
        self.db.refresh(c)
        logger.info("complaint_created id=%s user_id=%s", c.id, user.id)
        return c

    def list(self, user: User, **filters):
        return self.repo.list_owned(user.id, **filters)

    def update(self, user: User, complaint_id: uuid.UUID, data: ComplaintUpdate) -> Complaint:
        c = self.get(user, complaint_id)
        changes = data.model_dump(exclude_unset=True)
        new_status = changes.pop("status", None)
        for k, v in changes.items():
            setattr(c, k, v)
        if new_status:
            if c.status == ComplaintStatus.INVESTIGATING.value:
                raise WorkflowStateError("Wait for the investigation to finish before closing")
            c.status = new_status
            record_event(self.db, c.id, "status_changed", f"Status set to {new_status}")
        if changes:
            record_event(
                self.db, c.id, "complaint_updated", "Complaint details updated",
                {"fields": sorted(changes)},
            )
        self.db.commit()
        self.db.refresh(c)
        return c

    def delete(self, user: User, complaint_id: uuid.UUID, evidence_service) -> None:
        c = self.get(user, complaint_id)
        evidence_service.delete_files_for_complaint(c)
        self.repo.delete(c)
        self.db.commit()
        logger.info("complaint_deleted id=%s user_id=%s", complaint_id, user.id)

    def timeline(self, user: User, complaint_id: uuid.UUID):
        c = self.get(user, complaint_id)
        return self.repo.timeline(c.id)

    def set_status(self, complaint: Complaint, status: ComplaintStatus) -> None:
        complaint.status = status.value
