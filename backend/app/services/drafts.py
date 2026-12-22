from __future__ import annotations

import logging
import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.drafting import DraftingAgent, validate_draft
from app.agents.schemas import DraftResult
from app.core.errors import NotFoundError, WorkflowStateError
from app.models import ComplaintDraft, Investigation, User
from app.schemas.draft import DraftEditRequest, DraftGenerateRequest
from app.services import budget
from app.services.complaints import ComplaintService
from app.services.events import record_event
from app.workflows import inputs
from app.workflows.context import build_agent_context

logger = logging.getLogger("resolveai.drafts")

_REQUIRED = ("intake_result", "evidence_result", "policy_result", "rights_result", "eligibility_result")


class DraftService:
    def __init__(self, db: Session):
        self.db = db

    # ----------------------------------------------------------------- reads
    def list(self, user: User, complaint_id: uuid.UUID) -> list[ComplaintDraft]:
        c = ComplaintService(self.db).get(user, complaint_id)
        return list(self.db.scalars(select(ComplaintDraft).where(ComplaintDraft.complaint_id == c.id)
                                    .order_by(ComplaintDraft.version.desc())))

    def latest(self, user: User, complaint_id: uuid.UUID) -> ComplaintDraft:
        drafts = self.list(user, complaint_id)
        if not drafts:
            raise NotFoundError("No draft has been generated yet")
        return drafts[0]

    def get_owned(self, user: User, complaint_id: uuid.UUID, draft_id: uuid.UUID) -> ComplaintDraft:
        c = ComplaintService(self.db).get(user, complaint_id)
        d = self.db.scalar(select(ComplaintDraft).where(ComplaintDraft.id == draft_id,
                                                        ComplaintDraft.complaint_id == c.id))
        if d is None:
            raise NotFoundError("Draft not found")
        return d

    # ----------------------------------------------------------------- writes
    def _next_version(self, complaint_id) -> int:
        return (self.db.scalar(select(func.max(ComplaintDraft.version))
                               .where(ComplaintDraft.complaint_id == complaint_id)) or 0) + 1

    def save_ai_draft(self, complaint_id, result: DraftResult) -> ComplaintDraft:
        d = ComplaintDraft(
            complaint_id=complaint_id, version=self._next_version(complaint_id),
            draft_type=result.draft_type, content=result.body, origin="ai",
            validation_status=result.validation.status,
            validation_warnings=result.validation.warnings,
            references=result.references.model_dump(),
        )
        self.db.add(d)
        record_event(self.db, complaint_id, "draft_generated",
                     f"Draft v{d.version} generated ({result.draft_type})",
                     {"version": d.version})
        self.db.commit()
        self.db.refresh(d)
        return d

    # ------------------------------------------------- regenerate / user edit
    def _investigation_with_results(self, complaint_id) -> Investigation:
        inv = self.db.scalar(select(Investigation).where(Investigation.complaint_id == complaint_id)
                             .order_by(Investigation.created_at.desc()))
        if inv is None or any(getattr(inv, f) is None for f in _REQUIRED):
            raise WorkflowStateError("Run the investigation first: a draft needs its results")
        return inv

    def _input(self, user: User, complaint, inv: Investigation, draft_type, note):
        filenames = [d.filename for d in inputs.evidence_docs(self.db, complaint.id)]
        return inputs.drafting_input(
            facts=inputs.facts_from_complaint(complaint, user).model_dump(mode="json"),
            profile=inv.intake_result, evidence=inv.evidence_result, policy=inv.policy_result,
            rights=inv.rights_result, eligibility=inv.eligibility_result,
            filenames=filenames, draft_type=draft_type, note=note,
        )

    def generate(self, user: User, complaint_id: uuid.UUID, req: DraftGenerateRequest) -> ComplaintDraft:
        c = ComplaintService(self.db).get(user, complaint_id)
        budget.check_user(self.db, user.id, kind="draft")
        inv = self._investigation_with_results(c.id)
        inp = self._input(user, c, inv, req.draft_type, req.revision_note)
        result = DraftingAgent().run(inp, build_agent_context(date.today()))
        return self.save_ai_draft(c.id, result)

    def edit(self, user: User, complaint_id: uuid.UUID, req: DraftEditRequest) -> ComplaintDraft:
        c = ComplaintService(self.db).get(user, complaint_id)
        base = self.latest(user, complaint_id)
        inv = self._investigation_with_results(c.id)
        inp = self._input(user, c, inv, base.draft_type, None)
        # Re-validate the user's text with the same deterministic checks as AI drafts.
        v = validate_draft(req.content, inp, simulated=bool(inv.is_simulated), today=date.today())
        d = ComplaintDraft(
            complaint_id=c.id, version=self._next_version(c.id), draft_type=base.draft_type,
            content=req.content, origin="user_edit", validation_status=v.status,
            validation_warnings=v.warnings, references=base.references,
        )
        self.db.add(d)
        record_event(self.db, c.id, "draft_edited", f"Draft edited (v{d.version})", {"version": d.version})
        self.db.commit()
        self.db.refresh(d)
        return d
