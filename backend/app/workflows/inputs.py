"""Builds agent inputs from database records / workflow state."""

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.drafting import CHANNEL_DRAFT
from app.agents.schemas import (
    ComplaintFacts,
    ComplaintProfile,
    ConsumerRightsResearch,
    DraftingAgentInput,
    EligibilityResult,
    EvidenceAnalysis,
    EvidenceDocInput,
    PolicyResearch,
)
from app.models import Complaint, Evidence, Submission, User


def facts_from_complaint(c: Complaint, user: User) -> ComplaintFacts:
    return ComplaintFacts(
        complaint_id=str(c.id), title=c.title, description=c.description, company_name=c.company_name,
        product_or_service=c.product_or_service, order_reference=c.order_reference,
        category=c.category,
        transaction_amount=float(c.transaction_amount) if c.transaction_amount is not None else None,
        transaction_date=c.transaction_date, desired_resolution=c.desired_resolution,
        prior_contact_date=c.prior_contact_date, prior_contact_summary=c.prior_contact_summary,
        consumer_name=user.name, consumer_email=user.email,
        consumer_phone=c.consumer_phone or user.phone, consumer_address=c.consumer_address,
    )


def evidence_docs(db: Session, complaint_id) -> list[EvidenceDocInput]:
    rows = db.scalars(select(Evidence).where(Evidence.complaint_id == complaint_id)
                      .order_by(Evidence.created_at))
    return [EvidenceDocInput(evidence_id=str(e.id), filename=e.original_filename, category=e.category,
                             extraction_status=e.extraction_status, extracted_text=e.extracted_text or "")
            for e in rows]


def escalation_context(db: Session, complaint: Complaint) -> dict[str, Any]:
    """Facts about earlier filings that drive the deterministic escalation ladder."""
    subs = list(db.scalars(select(Submission).where(Submission.complaint_id == complaint.id)
                           .order_by(Submission.created_at)))
    company_dates = [s.submission_date for s in subs
                     if s.channel == "company_support" and s.submission_date]
    nch = [s for s in subs if s.channel == "nch" and s.submission_date]
    prior = complaint.prior_contact_date
    if company_dates:
        prior = min([d for d in [prior, *company_dates] if d])
    return {
        "prior_contact_date": prior,
        "nch_submitted_on": nch[-1].submission_date if nch else None,
        "nch_resolved": bool(nch and nch[-1].status == "resolved"),
    }


def drafting_input(
    *, facts: dict, profile: dict, evidence: dict, policy: dict, rights: dict, eligibility: dict,
    filenames: list[str], draft_type: str | None = None, note: str | None = None,
) -> DraftingAgentInput:
    elig = EligibilityResult.model_validate(eligibility)
    return DraftingAgentInput(
        facts=ComplaintFacts.model_validate(facts),
        profile=ComplaintProfile.model_validate(profile),
        evidence=EvidenceAnalysis.model_validate(evidence),
        policy=PolicyResearch.model_validate(policy),
        rights=ConsumerRightsResearch.model_validate(rights),
        eligibility=elig,
        draft_type=draft_type or CHANNEL_DRAFT[elig.recommended_channel],
        evidence_filenames=filenames,
        revision_note=note,
    )


def today_str(d: date | None = None) -> str:
    return (d or date.today()).isoformat()
