import logging
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError, WorkflowStateError
from app.models import ComplaintDraft, Investigation, InvestigationEvent, User
from app.models.enums import ComplaintStatus
from app.services.complaints import ComplaintService
from app.services.drafts import DraftService
from app.services.events import record_event
from app.workflows import inputs, recorder
from app.workflows.context import build_agent_context
from app.workflows.runner import dispatch

logger = logging.getLogger("resolveai.investigation")

ANSWER_FIELDS = {"transaction_amount", "transaction_date", "desired_resolution", "order_reference",
                 "product_or_service", "prior_contact_date", "prior_contact_summary", "description"}


class InvestigationService:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------ reads
    def latest(self, user: User, complaint_id: uuid.UUID) -> Investigation:
        c = ComplaintService(self.db).get(user, complaint_id)
        inv = self.db.scalar(select(Investigation).where(Investigation.complaint_id == c.id)
                             .order_by(Investigation.created_at.desc()))
        if inv is None:
            raise NotFoundError("No investigation has been started for this complaint")
        return inv

    def events(self, user: User, complaint_id: uuid.UUID, after: int) -> tuple[Investigation, list]:
        inv = self.latest(user, complaint_id)
        rows = list(self.db.scalars(select(InvestigationEvent).where(
            InvestigationEvent.investigation_id == inv.id, InvestigationEvent.id > after)
            .order_by(InvestigationEvent.id)))
        return inv, rows

    # ------------------------------------------------------------------ start
    def start(self, user: User, complaint_id: uuid.UUID) -> Investigation:
        c = ComplaintService(self.db).get(user, complaint_id)
        current = self.db.scalar(select(Investigation).where(Investigation.complaint_id == c.id)
                                 .order_by(Investigation.created_at.desc()))
        if current and current.workflow_status in ("pending", "running"):
            raise ConflictError("An investigation is already running for this complaint")

        # Fail fast, loudly, if a real provider is missing credentials (MOCK_MODE=false).
        build_agent_context()

        if current and current.workflow_status in ("needs_info", "awaiting_approval"):
            current.workflow_status = "cancelled"
            self.db.add(InvestigationEvent(investigation_id=current.id, event_type="workflow_cancelled",
                                           message="Superseded by a new investigation"))
        inv = Investigation(complaint_id=c.id, workflow_status="pending",
                            is_simulated=get_settings().mock_mode)
        self.db.add(inv)
        c.status = ComplaintStatus.INVESTIGATING.value
        record_event(self.db, c.id, "investigation_started", "AI investigation started")
        self.db.commit()
        self.db.refresh(inv)

        state = {
            "complaint_id": str(c.id), "user_id": str(user.id), "investigation_id": str(inv.id),
            "today": inputs.today_str(), "complaint_description": c.description,
            "facts": inputs.facts_from_complaint(c, user).model_dump(mode="json"),
            "user_answers": {}, "workflow_status": "running", "regen_count": 0,
            "attempts": {}, "failed_agents": [], "errors": [], "execution_logs": [],
        }
        recorder.emit(inv.id, "workflow_started", "Investigation started", "supervisor")
        dispatch(inv.id, {"kind": "start", "state": state})
        self.db.refresh(inv)
        return inv

    # ---------------------------------------------------------------- answers
    def answer(self, user: User, complaint_id: uuid.UUID, answers: dict[str, str]) -> Investigation:
        inv = self.latest(user, complaint_id)
        if inv.workflow_status != "needs_info":
            raise WorkflowStateError("The investigation is not waiting for information")
        c = ComplaintService(self.db).get(user, complaint_id)

        unknown = set(answers) - ANSWER_FIELDS
        if unknown:
            raise ValidationAppError("Unknown answer field(s)", sorted(unknown))
        errors: list[dict] = []
        parsed: dict = {}
        for k, raw in answers.items():
            raw = raw.strip()
            if not raw:
                continue
            try:
                if k == "transaction_amount":
                    v = Decimal(raw.replace(",", ""))
                    if v < 0:
                        raise ValueError("must not be negative")
                    parsed[k] = v
                elif k in ("transaction_date", "prior_contact_date"):
                    d = date.fromisoformat(raw)
                    if d > date.today():
                        raise ValueError("cannot be in the future")
                    parsed[k] = d
                elif k == "description":
                    parsed[k] = f"{c.description}\n\n{raw}"
                else:
                    parsed[k] = raw[:2000]
            except (ValueError, InvalidOperation) as exc:
                errors.append({"field": k, "message": str(exc) or "invalid value"})
        if errors:
            raise ValidationAppError("Some answers are invalid", errors)
        if not parsed:
            raise ValidationAppError("No answers provided")
        for k, v in parsed.items():
            setattr(c, k, v)
        record_event(self.db, c.id, "info_provided", "Missing information provided",
                     {"fields": sorted(parsed)})
        inv.workflow_status = "running"
        c.status = ComplaintStatus.INVESTIGATING.value
        self.db.commit()

        recorder.emit(inv.id, "workflow_resumed", "Information received. Resuming investigation",
                      "supervisor", {"fields": sorted(parsed)})
        facts = inputs.facts_from_complaint(c, user).model_dump(mode="json")
        dispatch(inv.id, {"kind": "resume", "value": {"facts": facts, "answers": {k: str(v) for k, v in parsed.items()}}})
        self.db.refresh(inv)
        return inv

    # ---------------------------------------------------------------- approval
    def approve(self, user: User, complaint_id: uuid.UUID, draft_id: uuid.UUID | None):
        inv = self.latest(user, complaint_id)
        if inv.workflow_status != "awaiting_approval":
            raise WorkflowStateError("There is no draft waiting for approval")
        drafts = DraftService(self.db)
        draft: ComplaintDraft = (drafts.get_owned(user, complaint_id, draft_id) if draft_id
                                 else drafts.latest(user, complaint_id))
        if draft.validation_status == "fail":
            raise ValidationAppError(
                "This draft has critical validation problems. Edit or regenerate it before approving.",
                draft.validation_warnings)
        draft.approved_at = datetime.now(timezone.utc)
        inv.workflow_status = "running"
        record_event(self.db, complaint_id, "draft_approved", f"You approved draft v{draft.version}",
                     {"version": draft.version})
        self.db.commit()

        recorder.emit(inv.id, "workflow_resumed", f"Draft v{draft.version} approved by you. "
                      "Preparing the filing package", "supervisor")
        dispatch(inv.id, {"kind": "resume", "value": {
            "draft_id": str(draft.id), "draft_text": draft.content, "version": draft.version,
            "approved_at": draft.approved_at.isoformat()}})
        self.db.refresh(inv)
        self.db.refresh(draft)
        return draft, inv
