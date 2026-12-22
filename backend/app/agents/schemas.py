"""Input/output contracts for every agent. All agent I/O is validated Pydantic."""

from datetime import date as _date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Verification = Literal["verified_source", "ai_generated", "needs_verification", "simulated"]


# --------------------------------------------------------------- shared types
class SourceRef(BaseModel):
    title: str
    url: str | None = None
    source_type: Literal["policy", "legal", "portal", "evidence"] = "policy"
    retrieved_at: datetime | None = None
    verification_status: Verification = "ai_generated"
    confidence: float = Field(ge=0, le=1, default=0.5)
    # Added in Phase 2 (all optional, so existing payloads stay valid):
    source_class: Literal["official", "company_site", "secondary", "simulated"] | None = None
    published: str | None = None
    excerpt: str | None = None


class MissingItem(BaseModel):
    field: str
    question: str
    severity: Literal["blocking", "recommended"] = "recommended"


class ComplaintFacts(BaseModel):
    """Verbatim facts taken from the complaint record. The single source of truth for drafts."""

    complaint_id: str
    title: str
    description: str
    company_name: str
    product_or_service: str | None = None
    order_reference: str | None = None
    category: str = "other"
    transaction_amount: float | None = None
    transaction_date: _date | None = None
    desired_resolution: str | None = None
    prior_contact_date: _date | None = None
    prior_contact_summary: str | None = None
    consumer_name: str | None = None
    consumer_email: str | None = None
    consumer_phone: str | None = None
    consumer_address: str | None = None


# ----------------------------------------------------------------- 1. Intake
class IntakeInput(BaseModel):
    facts: ComplaintFacts
    answers: dict[str, str] = {}


class ComplaintProfile(BaseModel):
    company: str | None
    product_or_service: str | None
    order_reference: str | None = None
    transaction_date: _date | None
    amount: float | None
    category: str
    desired_resolution: str | None
    summary: str
    chronology: list[str] = []
    is_ecommerce: bool = False
    missing_information: list[MissingItem] = []
    follow_up_questions: list[str] = []
    confidence: float = 0.7
    verification_status: Verification = "ai_generated"


class IntakeLLMOutput(BaseModel):
    """What the LLM contributes: interpretation only. Facts come from the record."""

    summary: str
    category: str
    chronology: list[str] = []
    is_ecommerce: bool = False
    follow_up_questions: list[str] = []


# ------------------------------------------------------------ 2. Evidence
class EvidenceDocInput(BaseModel):
    evidence_id: str
    filename: str
    category: str
    extraction_status: str
    extracted_text: str = ""


class EvidenceAgentInput(BaseModel):
    profile: ComplaintProfile
    documents: list[EvidenceDocInput] = []


class WarrantyDetail(BaseModel):
    period_months: int | None = None
    excerpt: str


class DocAnalysis(BaseModel):
    evidence_id: str
    filename: str
    doc_type: str
    companies: list[str] = []
    dates: list[str] = []
    amounts: list[float] = []
    order_ids: list[str] = []
    warranty: WarrantyDetail | None = None
    key_statements: list[str] = []
    text_available: bool = True
    simulated_extraction: bool = False


class EvidenceLink(BaseModel):
    claim: str
    evidence_id: str
    filename: str
    excerpt: str


class Inconsistency(BaseModel):
    description: str
    severity: Literal["info", "warning", "critical"] = "warning"
    evidence_ids: list[str] = []


class EvidenceLLMOutput(BaseModel):
    summary: str
    overall_strength: Literal["none", "low", "medium", "high"]


class EvidenceAnalysis(BaseModel):
    documents: list[DocAnalysis] = []
    links: list[EvidenceLink] = []
    missing_evidence: list[str] = []
    inconsistencies: list[Inconsistency] = []
    summary: str
    overall_strength: Literal["none", "low", "medium", "high"] = "none"
    verification_status: Verification = "ai_generated"


# ------------------------------------------------------------ 3. Policy
class ResearchPlan(BaseModel):
    """What the model reports after proposing extra searches. Informational: the findings come from the grounded results."""

    rationale: str = Field(default="", max_length=400)
    queries_run: list[str] = Field(default_factory=list, max_length=10)


class PolicyAgentInput(BaseModel):
    profile: ComplaintProfile


class PolicyFinding(BaseModel):
    policy_type: Literal["refund", "return", "cancellation", "warranty", "terms", "support"]
    title: str
    clause_excerpt: str
    summary: str
    source: SourceRef
    confidence: float = Field(ge=0, le=1)
    notes: list[str] = []


class PolicyLLMItem(BaseModel):
    result_index: int
    policy_type: Literal["refund", "return", "cancellation", "warranty", "terms", "support"]
    relevant: bool = True
    summary: str
    clause_excerpt: str


class PolicyLLMOutput(BaseModel):
    items: list[PolicyLLMItem] = []
    conflicts_or_outdated: list[str] = []


class PolicyResearch(BaseModel):
    findings: list[PolicyFinding] = []
    conflicts_or_outdated: list[str] = []
    queries: list[str] = []
    sources: list[SourceRef] = []
    is_simulated: bool = False
    verification_status: Verification = "ai_generated"
    warnings: list[str] = []  # failed searches, dropped results, anything the user should know about coverage


# --------------------------------------------------------------- 4. Rights
class RightsAgentInput(BaseModel):
    profile: ComplaintProfile
    # Not read by the agent. Optional so that rights research can run in parallel with policy research.
    policy: PolicyResearch | None = None


class RightFinding(BaseModel):
    concept: str
    provision: str  # e.g. "Consumer Protection Act, 2019 - Section 2(47)"
    instrument: str
    why_it_may_apply: str
    limitations: str
    source: SourceRef
    verification_status: Verification = "needs_verification"
    confidence: float = Field(ge=0, le=1, default=0.5)
    kb_id: str
    # RAG provenance (Phase 2; absent for the mock demo index): the verbatim passage and where it came from.
    excerpt: str | None = None
    section_ref: str | None = None
    page: int | None = None
    last_verified: str | None = None
    notes: list[str] = []


class RightsLLMItem(BaseModel):
    kb_id: str
    why_it_may_apply: str
    limitations: str


class RightsLLMOutput(BaseModel):
    items: list[RightsLLMItem] = []
    uncertainties: list[str] = []


class ConsumerRightsResearch(BaseModel):
    findings: list[RightFinding] = []
    uncertainties: list[str] = []
    disclaimer: str = (
        "This is general information to help you prepare a grievance, not legal advice. "
        "Provisions listed are potentially relevant and must be verified against the official "
        "text. Consult a qualified legal professional for advice on your specific case."
    )
    verification_status: Verification = "needs_verification"


# ---------------------------------------------------------- 5. Eligibility
class EligibilityAgentInput(BaseModel):
    facts: ComplaintFacts
    profile: ComplaintProfile
    evidence: EvidenceAnalysis
    policy: PolicyResearch
    rights: ConsumerRightsResearch
    nch_submitted_on: _date | None = None
    nch_resolved: bool = False
    today: _date


class Prerequisite(BaseModel):
    label: str
    met: bool | None = None
    note: str = ""


class Deadline(BaseModel):
    label: str
    date: _date | None = None
    note: str = ""
    verification_status: Verification = "needs_verification"


class EligibilityLLMOutput(BaseModel):
    explanation: str


class EligibilityResult(BaseModel):
    recommended_channel: Literal["company_support", "nch", "e_jagriti"]
    alternative_channels: list[str] = []
    rationale_points: list[str] = []
    explanation: str
    prerequisites: list[Prerequisite] = []
    deadlines: list[Deadline] = []
    forum_note: str = ""
    limitation_status: Literal["within_period", "possibly_expired", "unknown"] = "unknown"
    next_steps: list[str] = []
    missing_information: list[MissingItem] = []
    decided_by: str = "deterministic_rules"
    verification_status: Verification = "needs_verification"


# ------------------------------------------------------------- 6. Drafting
class DraftingAgentInput(BaseModel):
    facts: ComplaintFacts
    profile: ComplaintProfile
    evidence: EvidenceAnalysis
    policy: PolicyResearch
    rights: ConsumerRightsResearch
    eligibility: EligibilityResult
    draft_type: str = "company_complaint"
    evidence_filenames: list[str] = []
    revision_note: str | None = None


class DraftLLMOutput(BaseModel):
    issue_narrative: str
    resolution_request: str


class DraftReferences(BaseModel):
    evidence: list[str] = []
    policy: list[dict[str, Any]] = []
    legal: list[dict[str, Any]] = []


class DraftValidation(BaseModel):
    status: Literal["pass", "warn", "fail"] = "pass"
    warnings: list[str] = []


class DraftResult(BaseModel):
    draft_type: str
    subject: str
    body: str
    references: DraftReferences
    validation: DraftValidation
    supporting_documents: list[str] = []
    verification_status: Verification = "ai_generated"


# --------------------------------------------------------- 7. Filing/tracking
class FilingAgentInput(BaseModel):
    facts: ComplaintFacts
    channel: Literal["company_support", "nch", "e_jagriti"]
    approved_draft_text: str
    evidence_filenames: list[str] = []
    eligibility: EligibilityResult
    today: _date


class FollowUpPlanItem(BaseModel):
    after_days: int
    action: str


class FilingResult(BaseModel):
    channel: str
    portal_name: str
    portal_url: str
    is_simulated: bool
    steps: list[str]
    checklist: list[dict[str, Any]]
    fields: dict[str, Any]
    warnings: list[str] = []
    follow_up_plan: list[FollowUpPlanItem] = []
    escalation_recommendation: str = ""
    requires_user_submission: bool = True
    note: str = ""


# -------------------------------------------------------------- 8. Supervisor
class ValidationIssue(BaseModel):
    severity: Literal["info", "warning", "critical"]
    message: str
    agent: str | None = None


class SupervisorBriefing(BaseModel):
    """Plain-language review notes for the user. Informational only: it never affects routing or ``passed``."""

    headline: str = Field(max_length=240)
    strengths: list[str] = Field(default_factory=list, max_length=4)
    double_check: list[str] = Field(default_factory=list, max_length=6)
    next_step: str = Field(max_length=300)


class SupervisorValidation(BaseModel):
    passed: bool
    issues: list[ValidationIssue] = []
    summary: str = ""
    briefing: SupervisorBriefing | None = None
    briefing_source: Literal["llm", "deterministic"] | None = None
    briefing_usage: dict[str, Any] | None = None
