import type { components } from "./schema";

type S = components["schemas"];

export type User = S["UserOut"];
export type AuthResponse = S["AuthResponse"];
export type LoginResponse = S["LoginResponse"];
export type Complaint = S["ComplaintOut"];
export type ComplaintListItem = S["ComplaintListItem"];
export type ComplaintCreate = S["ComplaintCreate"];
export type ComplaintUpdate = S["ComplaintUpdate"];
export type ComplaintPage = S["Page"];
export type ComplaintEvent = S["ComplaintEventOut"];
export type Evidence = S["EvidenceOut"];
export type EvidenceDetail = S["EvidenceDetail"];
export type VaultItem = S["VaultItem"];
export type Dashboard = S["DashboardSummary"];
export type Investigation = S["InvestigationOut"];
export type InvestigationEvent = S["InvestigationEventOut"];
export type EventsPage = S["EventsOut"];
export type AgentExecution = S["AgentExecutionOut"];
export type ResearchSource = S["ResearchSourceOut"];
export type Draft = S["DraftOut"];
export type Approval = S["ApprovalOut"];
export type Submission = S["SubmissionOut"];
export type Tracker = S["TrackerOut"];
export type FollowUp = S["FollowUpOut"];

/** Mirrors the backend literal in app/agents/schemas.py. */
export type VerificationStatus = "verified_source" | "ai_generated" | "needs_verification" | "simulated";
export type Channel = "company_support" | "nch" | "e_jagriti";

export const CATEGORIES: { value: string; label: string }[] = [
  { value: "defective_product", label: "Defective product" },
  { value: "refund_denied", label: "Refund denied" },
  { value: "delayed_delivery", label: "Delayed delivery" },
  { value: "warranty_rejected", label: "Warranty claim rejected" },
  { value: "unfair_cancellation", label: "Unfair cancellation charges" },
  { value: "incorrect_billing", label: "Incorrect billing" },
  { value: "subscription_dispute", label: "Subscription dispute" },
  { value: "service_not_delivered", label: "Service not delivered" },
  { value: "unresponsive_support", label: "Unresponsive support" },
  { value: "return_refused", label: "Return refused" },
  { value: "other", label: "Other" },
];

export const EVIDENCE_CATEGORIES: { value: string; label: string }[] = [
  { value: "invoice", label: "Invoice" },
  { value: "receipt", label: "Receipt" },
  { value: "screenshot", label: "Screenshot" },
  { value: "email", label: "Email" },
  { value: "warranty", label: "Warranty" },
  { value: "order_confirmation", label: "Order confirmation" },
  { value: "payment_record", label: "Payment record" },
  { value: "communication", label: "Communication" },
  { value: "other", label: "Other" },
];

export const COMPLAINT_STATUSES = [
  "draft", "investigating", "needs_info", "awaiting_approval", "approved", "submitted", "escalated", "resolved", "closed",
] as const;

export const CHANNEL_LABELS: Record<string, string> = {
  company_support: "Company customer support",
  nch: "National Consumer Helpline (NCH)",
  e_jagriti: "e-Jagriti consumer commission portal",
};

export const DRAFT_TYPE_LABELS: Record<string, string> = {
  company_complaint: "Complaint to the company",
  nch_grievance: "NCH grievance",
  escalation_letter: "Escalation letter",
  follow_up: "Follow-up message",
  commission_prep: "Consumer commission preparation notes",
};

/* ---- Typed views of the JSON result blobs returned inside an Investigation ---- */

export interface SourceRef {
  title: string;
  url: string | null;
  source_type: string;
  retrieved_at: string | null;
  verification_status: VerificationStatus;
  confidence: number | null;
}
export interface MissingItem { field: string; question: string; severity: "blocking" | "recommended" }

export interface IntakeResult {
  company: string;
  product_or_service: string | null;
  order_reference: string | null;
  transaction_date: string | null;
  amount: number | null;
  category: string;
  desired_resolution: string | null;
  summary: string;
  chronology: string[];
  is_ecommerce: boolean;
  missing_information: MissingItem[];
  follow_up_questions: string[];
  confidence: number;
  verification_status: VerificationStatus;
}
export interface EvidenceDocResult {
  evidence_id: string;
  filename: string;
  doc_type: string;
  companies: string[];
  dates: string[];
  amounts: number[];
  order_ids: string[];
  key_statements: string[];
  text_available: boolean;
  simulated_extraction: boolean;
}
export interface EvidenceResult {
  documents: EvidenceDocResult[];
  links: { claim: string; evidence_id: string; filename: string; excerpt: string }[];
  missing_evidence: string[];
  inconsistencies: { description: string; severity: "info" | "warning" | "critical"; evidence_ids: string[] }[];
  summary: string;
  overall_strength: "none" | "low" | "medium" | "high";
  verification_status: VerificationStatus;
}
export interface PolicyResult {
  findings: {
    policy_type: string;
    title: string;
    clause_excerpt: string;
    summary: string;
    source: SourceRef;
    confidence: number;
    notes: string[];
  }[];
  conflicts_or_outdated: string[];
  queries: string[];
  sources: SourceRef[];
  is_simulated: boolean;
  verification_status: VerificationStatus;
}
export interface RightsResult {
  findings: {
    concept: string;
    provision: string;
    instrument: string;
    why_it_may_apply: string;
    limitations: string;
    source: SourceRef;
    verification_status: VerificationStatus;
    confidence: number;
    kb_id: string;
  }[];
  uncertainties: string[];
  disclaimer: string;
  verification_status: VerificationStatus;
}
export interface EligibilityResult {
  recommended_channel: Channel;
  alternative_channels: Channel[];
  rationale_points: string[];
  explanation: string;
  prerequisites: { label: string; met: boolean; note: string }[];
  deadlines: { label: string; date: string | null; note: string; verification_status: VerificationStatus }[];
  forum_note: string;
  limitation_status: "within_period" | "possibly_expired" | "unknown";
  next_steps: string[];
  missing_information: MissingItem[];
  decided_by: string;
  verification_status: VerificationStatus;
}

export interface DraftReferences {
  evidence?: string[];
  policy?: { title: string; url: string | null; status: VerificationStatus }[];
  legal?: { provision: string; kb_id: string; status?: VerificationStatus; url?: string | null }[];
}

export interface FilingPreparation {
  channel?: Channel;
  portal_name?: string;
  portal_url?: string;
  is_simulated?: boolean;
  steps?: string[];
  checklist?: { label: string; required: boolean; done: boolean }[];
  fields?: Record<string, unknown>;
  warnings?: string[];
  follow_up_plan?: { after_days: number; action: string }[];
  escalation_recommendation?: string;
  requires_user_submission?: boolean;
  note?: string;
}

export function asResult<T>(value: unknown): T | null {
  return value && typeof value === "object" ? (value as T) : null;
}

export type AdminOverview = S["AdminOverview"];
export type AdminExecution = S["ExecutionRow"];
export type AdminUsage = S["UsageReport"];
export type AdminMetrics = S["AdminMetrics"];
export type AdminAuditRow = S["AuditRow"];
