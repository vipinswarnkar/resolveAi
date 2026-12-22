from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.schemas import FilingResult
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationAppError, WorkflowStateError
from app.integrations import factory
from app.integrations.gov_guidance import CHANNEL_LABELS
from app.models import Complaint, FollowUp, Investigation, Submission, User
from app.models.enums import ComplaintStatus
from app.rules import eligibility as rules
from app.schemas.submission import (
    FollowUpCreate,
    FollowUpOut,
    SubmissionRecord,
    SubmissionUpdate,
    TrackerOut,
)
from app.services.complaints import ComplaintService
from app.services.events import record_event
from app.workflows import inputs

logger = logging.getLogger("resolveai.submissions")

_TRANSITIONS = {
    "submitted": {"acknowledged", "company_responded", "escalated", "resolved", "rejected"},
    "acknowledged": {"company_responded", "escalated", "resolved", "rejected"},
    "company_responded": {"acknowledged", "escalated", "resolved", "rejected"},
    "rejected": {"escalated", "resolved"},
    "escalated": {"resolved", "rejected", "company_responded"},
    "resolved": set(),
}
_COMPLAINT_STATUS = {
    "submitted": ComplaintStatus.SUBMITTED, "acknowledged": ComplaintStatus.SUBMITTED,
    "company_responded": ComplaintStatus.SUBMITTED, "rejected": ComplaintStatus.SUBMITTED,
    "escalated": ComplaintStatus.ESCALATED, "resolved": ComplaintStatus.RESOLVED,
}


class SubmissionService:
    def __init__(self, db: Session):
        self.db = db

    # ------------------------------------------------------------------ reads
    def list(self, user: User, complaint_id: uuid.UUID) -> list[Submission]:
        c = ComplaintService(self.db).get(user, complaint_id)
        return list(self.db.scalars(select(Submission).where(Submission.complaint_id == c.id)
                                    .order_by(Submission.created_at.desc())))

    def latest(self, user: User, complaint_id: uuid.UUID) -> Submission:
        subs = self.list(user, complaint_id)
        if not subs:
            raise NotFoundError("No submission has been prepared yet")
        return subs[0]

    # ------------------------------------------------- created by the workflow
    def create_prepared(self, complaint_id, filing: FilingResult) -> Submission:
        existing = self.db.scalar(select(Submission).where(
            Submission.complaint_id == complaint_id, Submission.channel == filing.channel,
            Submission.status == "prepared"))
        prep = filing.model_dump(mode="json")
        if existing:
            existing.preparation = prep
            existing.is_simulated = filing.is_simulated
            existing.revision = (existing.revision or 1) + 1
            sub = existing
        else:
            sub = Submission(complaint_id=complaint_id, channel=filing.channel, status="prepared",
                             is_simulated=filing.is_simulated, preparation=prep)
            self.db.add(sub)
        record_event(self.db, complaint_id, "submission_prepared",
                     f"Filing package prepared for {CHANNEL_LABELS[filing.channel]}",
                     {"channel": filing.channel, "simulated": filing.is_simulated})
        self.db.commit()
        self.db.refresh(sub)
        return sub

    # ---------------------------------------------------- user-driven changes
    def _schedule_reminders(self, sub: Submission, on: date) -> None:
        plan = (sub.preparation or {}).get("follow_up_plan", [])
        for item in plan:
            self.db.add(FollowUp(complaint_id=sub.complaint_id, kind="reminder", note=item["action"],
                                 due_date=on + timedelta(days=int(item["after_days"]))))

    def record(self, user: User, complaint_id: uuid.UUID, data: SubmissionRecord) -> Submission:
        c = ComplaintService(self.db).get(user, complaint_id)
        channel = data.channel
        prepared = self.db.scalar(select(Submission).where(
            Submission.complaint_id == c.id, Submission.status == "prepared",
            *([Submission.channel == channel] if channel else []))
            .order_by(Submission.created_at.desc()))
        if prepared is None:
            if not channel:
                raise WorkflowStateError("Nothing has been prepared yet. Approve a draft first, or "
                                         "specify the channel you filed on.")
            prepared = Submission(complaint_id=c.id, channel=channel, status="prepared",
                                  is_simulated=False)
            self.db.add(prepared)
        ref = data.reference_number.strip()
        duplicate = self.db.scalar(select(Submission.id).where(
            Submission.complaint_id == c.id, Submission.status == "submitted",
            Submission.channel == prepared.channel, func.lower(Submission.reference_number) == ref.lower()))
        if duplicate is not None:
            # a second click, a retried request or a double entry must not create another record and another set of reminders
            self.db.rollback()
            raise ConflictError(f"A submission with reference {ref} is already recorded for this complaint on that channel")
        prepared.reference_number = ref
        prepared.submission_date = data.submission_date
        prepared.notes = data.notes
        prepared.status = "submitted"
        c.status = ComplaintStatus.SUBMITTED.value
        self._schedule_reminders(prepared, data.submission_date)
        record_event(self.db, c.id, "submission_recorded",
                     f"Filed via {CHANNEL_LABELS[prepared.channel]}; reference {prepared.reference_number}",
                     {"channel": prepared.channel, "reference": prepared.reference_number})
        self.db.commit()
        self.db.refresh(prepared)
        return prepared

    def simulate(self, user: User, complaint_id: uuid.UUID) -> Submission:
        if not get_settings().mock_mode:
            raise ValidationAppError("Simulated submission is only available in MOCK_MODE")
        sub = self.latest(user, complaint_id)
        if sub.status != "prepared":
            raise ConflictError("The latest submission has already been recorded")
        c = ComplaintService(self.db).get(user, complaint_id)
        provider = factory.get_gov_provider(sub.channel)
        sim = provider.simulate_submit({
            "complaint_id": str(c.id), "draft_text": (sub.preparation or {}).get("fields", {})
            .get("grievance_text", "")})
        sub.reference_number = sim.reference_number
        sub.submission_date = date.today()
        sub.status = "submitted"
        sub.is_simulated = True
        sub.notes = sim.message
        c.status = ComplaintStatus.SUBMITTED.value
        self._schedule_reminders(sub, date.today())
        record_event(self.db, c.id, "submission_simulated",
                     f"SIMULATED filing via {CHANNEL_LABELS[sub.channel]} (nothing was actually filed)",
                     {"channel": sub.channel, "reference": sim.reference_number, "simulated": True})
        self.db.commit()
        self.db.refresh(sub)
        return sub

    def update(self, user: User, complaint_id: uuid.UUID, data: SubmissionUpdate) -> Submission:
        sub = self.latest(user, complaint_id)
        c = ComplaintService(self.db).get(user, complaint_id)
        if sub.status == "prepared" and data.status:
            raise WorkflowStateError("Record the filing (reference number and date) first")
        if data.status:
            if data.status != sub.status and data.status not in _TRANSITIONS.get(sub.status, set()):
                raise ConflictError(f"Cannot move a submission from '{sub.status}' to '{data.status}'")
            sub.status = data.status
            c.status = _COMPLAINT_STATUS[data.status].value
            record_event(self.db, c.id, "submission_status", f"Submission status: {data.status}",
                         {"status": data.status})
        if data.reference_number:
            sub.reference_number = data.reference_number.strip()
        if data.notes is not None:
            sub.notes = data.notes
        if data.company_response:
            sub.company_response = data.company_response
            self.db.add(FollowUp(complaint_id=c.id, kind="company_response", note=data.company_response,
                                 completed=True))
            record_event(self.db, c.id, "company_response", "Company response recorded")
            if sub.status in ("submitted", "acknowledged") and not data.status:
                sub.status = "company_responded"
        self.db.commit()
        self.db.refresh(sub)
        if data.status:  # after the commit, in its own session; a mail problem never fails the update
            from app.notifications import service as mail

            mail.notify_complaint(c.id, "status_update", {"status": data.status.replace("_", " ")},
                                  f"status:{sub.id}:{data.status}")
        return sub

    # -------------------------------------------------------------- follow-ups
    def add_follow_up(self, user: User, complaint_id: uuid.UUID, data: FollowUpCreate) -> FollowUp:
        c = ComplaintService(self.db).get(user, complaint_id)
        fu = FollowUp(complaint_id=c.id, kind=data.kind, note=data.note, due_date=data.due_date,
                      completed=data.kind in ("follow_up_sent", "company_response", "note"))
        self.db.add(fu)
        record_event(self.db, c.id, "follow_up", f"Follow-up recorded ({data.kind})", {"kind": data.kind})
        if data.kind == "escalation":
            c.status = ComplaintStatus.ESCALATED.value
        self.db.commit()
        self.db.refresh(fu)
        return fu

    def list_follow_ups(self, user: User, complaint_id: uuid.UUID) -> list[FollowUp]:
        c = ComplaintService(self.db).get(user, complaint_id)
        return list(self.db.scalars(select(FollowUp).where(FollowUp.complaint_id == c.id)
                                    .order_by(FollowUp.created_at.desc())))

    def complete_follow_up(self, user: User, complaint_id: uuid.UUID, fu_id: uuid.UUID,
                           completed: bool) -> FollowUp:
        c = ComplaintService(self.db).get(user, complaint_id)
        fu = self.db.scalar(select(FollowUp).where(FollowUp.id == fu_id, FollowUp.complaint_id == c.id))
        if fu is None:
            raise NotFoundError("Follow-up not found")
        fu.completed = completed
        self.db.commit()
        self.db.refresh(fu)
        return fu

    # ----------------------------------------------------------------- tracker
    def tracker(self, user: User, complaint_id: uuid.UUID) -> TrackerOut:
        c = ComplaintService(self.db).get(user, complaint_id)
        inv = self.db.scalar(select(Investigation).where(Investigation.complaint_id == c.id)
                             .order_by(Investigation.created_at.desc()))
        subs = list(self.db.scalars(select(Submission).where(Submission.complaint_id == c.id)
                                    .order_by(Submission.created_at.desc())))
        sub = subs[0] if subs else None
        fus = self.list_follow_ups(user, complaint_id)
        today = date.today()

        stage, action, escalation = "not_started", "Start the AI investigation to prepare your complaint.", None
        if inv and inv.workflow_status in ("running", "pending"):
            stage, action = "investigating", "The investigation is running. This page updates as agents finish."
        elif inv and inv.workflow_status == "needs_info":
            stage, action = "needs_info", "Answer the missing-information questions so the investigation can continue."
        elif inv and inv.workflow_status == "awaiting_approval":
            stage, action = "awaiting_approval", "Review your complaint draft, edit it if needed, then approve it."
        if sub:
            label = CHANNEL_LABELS.get(sub.channel, sub.channel)
            if sub.status == "prepared":
                stage, action = "ready_to_file", f"File on: {label}. Then record the reference number here."
            elif sub.status == "resolved":
                stage, action = "resolved", "This complaint is marked resolved."
            elif sub.status == "escalated":
                stage, action = "escalated", "Escalated. Track notices and record every response."
            elif sub.status == "company_responded":
                stage, action = "company_responded", "Review the response. Mark resolved, or escalate if unsatisfactory."
            else:
                stage = "filed"
                ctx = inputs.escalation_context(self.db, c)
                dec = rules.recommend_channel(today=today, **ctx)
                days = (today - sub.submission_date).days if sub.submission_date else 0
                if dec.channel != sub.channel:
                    action = (f"{days} days since filing with no resolution recorded. Suggested next step: "
                              f"{CHANNEL_LABELS[dec.channel]}.")
                    escalation = " ".join(dec.reasons)
                else:
                    due = next((f for f in sorted([f for f in fus if not f.completed and f.due_date],
                                                  key=lambda f: f.due_date)), None)
                    action = (f"Next reminder: {due.note} (by {due.due_date})." if due
                              else "Wait for a response, then record it here.")
        if c.status == ComplaintStatus.RESOLVED.value:
            stage, action = "resolved", "This complaint is marked resolved."
        return TrackerOut(
            stage=stage, channel=sub.channel if sub else None,  # type: ignore[arg-type]
            reference_number=sub.reference_number if sub else None,
            submission_date=sub.submission_date if sub else None,
            submission_status=sub.status if sub else None,
            company_response=sub.company_response if sub else None,
            is_simulated=bool(sub and sub.is_simulated),
            follow_ups=[FollowUpOut.model_validate(f) for f in fus],
            next_action=action, escalation_recommendation=escalation,
        )


_ = Complaint
