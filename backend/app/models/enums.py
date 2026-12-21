from enum import Enum


class StrEnum(str, Enum):
    def __str__(self) -> str:  # pragma: no cover
        return self.value


class ComplaintStatus(StrEnum):
    DRAFT = "draft"
    INVESTIGATING = "investigating"
    NEEDS_INFO = "needs_info"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    SUBMITTED = "submitted"
    ESCALATED = "escalated"
    RESOLVED = "resolved"
    CLOSED = "closed"


ACTIVE_STATUSES = {
    ComplaintStatus.DRAFT,
    ComplaintStatus.INVESTIGATING,
    ComplaintStatus.NEEDS_INFO,
    ComplaintStatus.AWAITING_APPROVAL,
    ComplaintStatus.APPROVED,
    ComplaintStatus.SUBMITTED,
    ComplaintStatus.ESCALATED,
}


class ComplaintCategory(StrEnum):
    DEFECTIVE_PRODUCT = "defective_product"
    REFUND_DENIED = "refund_denied"
    DELAYED_DELIVERY = "delayed_delivery"
    WARRANTY_REJECTED = "warranty_rejected"
    UNFAIR_CANCELLATION = "unfair_cancellation"
    INCORRECT_BILLING = "incorrect_billing"
    SUBSCRIPTION_DISPUTE = "subscription_dispute"
    SERVICE_NOT_DELIVERED = "service_not_delivered"
    UNRESPONSIVE_SUPPORT = "unresponsive_support"
    RETURN_REFUSED = "return_refused"
    OTHER = "other"


class EvidenceCategory(StrEnum):
    INVOICE = "invoice"
    RECEIPT = "receipt"
    SCREENSHOT = "screenshot"
    EMAIL = "email"
    WARRANTY = "warranty"
    ORDER_CONFIRMATION = "order_confirmation"
    PAYMENT_RECORD = "payment_record"
    COMMUNICATION = "communication"
    OTHER = "other"


class ExtractionStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class WorkflowStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    NEEDS_INFO = "needs_info"          # paused: user must supply missing information
    AWAITING_APPROVAL = "awaiting_approval"  # paused: human approval checkpoint
    APPROVED = "approved"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AgentStatus(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    RETRYING = "retrying"


class Channel(StrEnum):
    COMPANY_SUPPORT = "company_support"
    NCH = "nch"
    E_JAGRITI = "e_jagriti"


class SubmissionStatus(StrEnum):
    PREPARED = "prepared"
    SUBMITTED = "submitted"
    ACKNOWLEDGED = "acknowledged"
    COMPANY_RESPONDED = "company_responded"
    ESCALATED = "escalated"
    RESOLVED = "resolved"
    REJECTED = "rejected"


class FollowUpKind(StrEnum):
    REMINDER = "reminder"
    FOLLOW_UP_SENT = "follow_up_sent"
    COMPANY_RESPONSE = "company_response"
    ESCALATION = "escalation"
    NOTE = "note"


class DraftType(StrEnum):
    COMPANY_COMPLAINT = "company_complaint"
    NCH_GRIEVANCE = "nch_grievance"
    ESCALATION_LETTER = "escalation_letter"
    FOLLOW_UP = "follow_up"
    COMMISSION_PREP = "commission_prep"


class VerificationStatus(StrEnum):
    VERIFIED_SOURCE = "verified_source"
    AI_GENERATED = "ai_generated"
    NEEDS_VERIFICATION = "needs_verification"
    SIMULATED = "simulated"
