import type { Investigation } from "@/api/types";
import { CHANNEL_LABELS, asResult, type EligibilityResult, type EvidenceResult, type IntakeResult, type PolicyResult, type RightsResult } from "@/api/types";

export interface AgentMeta {
  key: string;
  label: string;
  purpose: string;
  dependsOn: string[];
  critical: boolean;
  /** What happens if it fails after its retries. */
  onFailure: string;
}

/** What each agent is for and what it depends on. Mirrors docs/AGENT_WORKFLOW.md and the backend graph. */
export const AGENT_META: Record<string, AgentMeta> = {
  intake: { key: "intake", label: "Intake", critical: true, dependsOn: [],
    purpose: "Turns the form and the free text into a structured complaint profile: category, chronology, desired outcome, and a list of what is still missing.",
    onFailure: "The run fails: nothing else can start without a structured complaint." },
  evidence: { key: "evidence", label: "Evidence intelligence", critical: false, dependsOn: ["intake"],
    purpose: "Reads each document, extracts amounts, dates and order references with deterministic extractors, links documents to your claims, and flags inconsistencies and missing evidence.",
    onFailure: "The run continues without it and says so; the draft then rests on your own account only." },
  policy: { key: "policy", label: "Policy research", critical: false, dependsOn: ["intake"],
    purpose: "Looks for the company's own refund, return and warranty terms and keeps the source, the time retrieved and a verification label for each finding.",
    onFailure: "The run continues without it and says so." },
  rights: { key: "rights", label: "Consumer rights", critical: false, dependsOn: ["intake"],
    purpose: "Points to consumer-protection provisions that may be relevant, only from a curated knowledge base. It cannot invent law, and every pointer is marked as needing verification.",
    onFailure: "The run continues without it and says so." },
  eligibility: { key: "eligibility", label: "Eligibility and routing", critical: true, dependsOn: ["intake", "evidence", "policy", "rights"],
    purpose: "Plain rules (not a language model) choose company support, the National Consumer Helpline or e-Jagriti, with prerequisites, indicative deadlines and a limitation check.",
    onFailure: "The run fails: no route can be recommended." },
  drafting: { key: "drafting", label: "Complaint drafting", critical: true, dependsOn: ["eligibility", "evidence", "policy", "rights"],
    purpose: "Writes the complaint using only facts that trace to your records, then runs a deterministic validator over amounts, dates and references.",
    onFailure: "The run fails: there is nothing to review." },
  filing: { key: "filing", label: "Filing and tracking", critical: true, dependsOn: ["drafting"],
    purpose: "Only after you approve the draft: prepares step-by-step portal guidance, a checklist and a follow-up plan. It never submits anything and never completes a login or CAPTCHA.",
    onFailure: "The run fails; the approved draft is kept and the step can be resumed." },
  supervisor: { key: "supervisor", label: "Supervisor", critical: true, dependsOn: [],
    purpose: "Routes between the agents as a pure function of the stored state, runs independent agents in parallel, retries failures, validates the whole result and pauses for your approval.",
    onFailure: "Not applicable: it is the orchestrator." },
};

const bullets = (xs: (string | null | undefined | false)[]) => xs.filter((x): x is string => !!x);

/** Short, factual findings for one agent, taken from its structured result. A summary of the output, not model reasoning. */
export function agentFindings(key: string, inv: Investigation | null | undefined, eventCount = 0): string[] {
  if (!inv) return [];
  const intake = asResult<IntakeResult>(inv.intake_result), ev = asResult<EvidenceResult>(inv.evidence_result), pol = asResult<PolicyResult>(inv.policy_result);
  const rights = asResult<RightsResult>(inv.rights_result), elig = asResult<EligibilityResult>(inv.eligibility_result);
  const final = (inv.final_result ?? {}) as { validation?: { briefing?: { headline?: string; double_check?: string[] } }; submission?: { channel?: string; requires_user_submission?: boolean }; draft_version?: number; recommended_channel?: string };
  switch (key) {
    case "intake":
      return !intake ? [] : bullets([`Category: ${intake.category.replace(/_/g, " ")}; company: ${intake.company}`, ...intake.chronology.slice(0, 3), intake.missing_information.length ? `${intake.missing_information.length} item(s) still missing` : "Nothing blocking is missing"]);
    case "evidence":
      return !ev ? [] : bullets([`${ev.documents.length} document(s) read; overall strength ${ev.overall_strength}`, ...ev.inconsistencies.map((i) => `Flag: ${i.description}`), ...ev.missing_evidence.map((m) => `Missing: ${m}`)]);
    case "policy":
      return !pol ? [] : bullets([...pol.findings.map((f) => `${f.title}${pol.is_simulated ? " (simulated source)" : ""}`), ...pol.conflicts_or_outdated.map((c) => `Note: ${c}`)]);
    case "rights":
      return !rights ? [] : bullets([...rights.findings.slice(0, 5).map((f) => `${f.provision} (${f.instrument}), needs verification`), rights.findings.length > 5 ? `and ${rights.findings.length - 5} more` : null]);
    case "eligibility":
      return !elig ? [] : bullets([`Recommended: ${CHANNEL_LABELS[elig.recommended_channel] ?? elig.recommended_channel}`, ...elig.rationale_points, `Limitation: ${elig.limitation_status.replace(/_/g, " ")}`]);
    case "drafting":
      return bullets([final.draft_version ? `Draft v${final.draft_version} written and checked` : null, final.validation?.briefing?.headline, ...(final.validation?.briefing?.double_check ?? [])]);
    case "filing":
      return final.submission ? bullets([`Guidance prepared for ${CHANNEL_LABELS[final.submission.channel ?? ""] ?? final.submission.channel}`, final.submission.requires_user_submission ? "You file it yourself on the portal; nothing was submitted" : null]) : [];
    case "supervisor":
      return bullets([eventCount ? `${eventCount} workflow event(s) recorded` : null, "Independent agents run in parallel; the run pauses for your approval before filing"]);
    default:
      return [];
  }
}

/** The structured result an agent produced, for the "structured result" view. */
export function agentResult(key: string, inv: Investigation | null | undefined): unknown {
  if (!inv) return null;
  const final = (inv.final_result ?? {}) as { validation?: unknown; submission?: unknown };
  switch (key) {
    case "intake": return inv.intake_result;
    case "evidence": return inv.evidence_result;
    case "policy": return inv.policy_result;
    case "rights": return inv.rights_result;
    case "eligibility": return inv.eligibility_result;
    case "drafting": return final.validation ?? null;
    case "filing": return final.submission ?? null;
    default: return null;
  }
}
