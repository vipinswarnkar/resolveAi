"""Supervisor briefing: a short plain-language review note for the user, written by the LLM from structured results.

Boundaries (all enforced in code, not by prompt alone):

* It runs AFTER deterministic validation and cannot change ``passed``, the issues, or the routing.
* The model sees a small structured digest, never raw documents.
* The text is checked against the inputs before it is shown. It is rejected, and a deterministic briefing built only
  from the validation issues is used instead, if it contains an amount that is not in the user's records, a legal
  section/rule that is not in the retrieved findings, or a promise about the outcome.
"""

import re
from typing import Any

from app.agents.base import AgentContext
from app.agents.schemas import SupervisorBriefing, SupervisorValidation
from app.agents.tools import extractors as ex

_LEGAL_REF = re.compile(r"\b(?:Section|Rule)\s+\d+(?:\(\w+\))*", re.IGNORECASE)
_RS = re.compile(r"(?:₹|Rs\.?|INR)\s*[0-9][0-9,]*(?:\.[0-9]+)?", re.IGNORECASE)
_PROMISES = re.compile(
    r"\b(guarantee[ds]?|certain(?:ly)? to|will (?:definitely |certainly )?(?:win|succeed|be refunded|get (?:a |your )?refund)"
    r"|you (?:will|are going to) win|legal advice|you are entitled to)\b", re.IGNORECASE)

SYSTEM = (
    "You write a short review note for a consumer who is about to approve a complaint letter. Use ONLY the facts in "
    "the JSON digest. Do not add amounts, dates, section numbers or legal conclusions that are not in the digest. "
    "Never promise or predict an outcome and never give legal advice. Plain, calm language. Mention anything "
    "marked simulated or needs-verification as something to check."
)


def digest(state: dict[str, Any], validation: SupervisorValidation) -> dict[str, Any]:
    """The only information the model receives: counts, labels and the deterministic findings."""
    facts = state.get("facts") or {}
    intake = state.get("intake_profile") or {}
    evidence = state.get("evidence_analysis") or {}
    policy = state.get("policy_findings") or {}
    rights = state.get("consumer_rights_findings") or {}
    elig = state.get("eligibility_result") or {}
    draft = state.get("complaint_draft") or {}
    return {
        "company": facts.get("company_name"),
        "category": intake.get("category") or facts.get("category"),
        "amount": facts.get("transaction_amount"),
        "recommended_channel": elig.get("recommended_channel"),
        "evidence_strength": evidence.get("overall_strength"),
        "evidence_documents": len(evidence.get("documents", [])),
        "policy_findings": len(policy.get("findings", [])),
        "rights_findings": len(rights.get("findings", [])),
        "rights_need_verification": sum(1 for f in rights.get("findings", [])
                                        if f.get("verification_status") != "verified_source"),
        "draft_validation": (draft.get("validation") or {}).get("status"),
        "simulated": bool(policy.get("is_simulated") or state.get("is_simulated")),
        "validation_summary": validation.summary,
        "issues": [{"severity": i.severity, "message": i.message} for i in validation.issues][:8],
    }


def _allowed_amounts(state: dict[str, Any]) -> set[float]:
    facts = state.get("facts") or {}
    out: set[float] = set()
    if facts.get("transaction_amount") is not None:
        out.add(float(facts["transaction_amount"]))
    text = " ".join(str(facts.get(k) or "") for k in ("title", "description", "desired_resolution",
                                                        "prior_contact_summary"))
    out |= set(ex.extract_amounts(text))
    for d in (state.get("evidence_analysis") or {}).get("documents", []):
        out |= {float(a) for a in d.get("amounts", [])}
    return out


def check_grounding(b: SupervisorBriefing, state: dict[str, Any]) -> list[str]:
    """Reasons the briefing must not be shown (empty list = grounded)."""
    text = " ".join([b.headline, b.next_step, *b.strengths, *b.double_check])
    problems: list[str] = []
    allowed = _allowed_amounts(state)
    for m in _RS.findall(text):
        for v in ex.extract_amounts(m):
            if v not in allowed:
                problems.append(f"amount '{m.strip()}' is not in the user's records")
    known = " ".join(f.get("provision", "") for f in
                     (state.get("consumer_rights_findings") or {}).get("findings", [])).lower()
    for ref in set(_LEGAL_REF.findall(text)):
        if ref.lower() not in known:
            problems.append(f"legal reference '{ref}' is not among the retrieved findings")
    if _PROMISES.search(text):
        problems.append("it promises or predicts an outcome / gives legal advice")
    return problems


def deterministic_briefing(validation: SupervisorValidation) -> SupervisorBriefing:
    """Built only from the validation result; used when the model is unavailable or its text is not grounded."""
    notes = [i.message for i in validation.issues if i.severity in ("critical", "warning")][:6]
    infos = [i.message for i in validation.issues if i.severity == "info"][:2]
    return SupervisorBriefing(
        headline=validation.summary or "Review the investigation results.",
        strengths=[],
        double_check=(notes + infos)[:6],
        next_step=("Fix the critical issues above before approving." if not validation.passed
                   else "Read the draft carefully, check the legal pointers against the official text, then approve."),
    )


def make_briefing(state: dict[str, Any], validation: SupervisorValidation,
                  ctx: AgentContext) -> tuple[SupervisorBriefing, str]:
    """Return (briefing, source). Never raises: any failure yields the deterministic briefing."""
    dg = digest(state, validation)
    try:
        out = ctx.llm.complete_structured(
            task="briefing", system=SYSTEM, prompt="Digest:\n" + _json(dg),
            schema=SupervisorBriefing, context=dg,
        )
    except Exception:  # noqa: BLE001 - the briefing is optional; routing and validation never depend on it
        return deterministic_briefing(validation), "deterministic"
    if check_grounding(out, state):
        return deterministic_briefing(validation), "deterministic"
    return out, "llm"


def _json(d: dict[str, Any]) -> str:
    import json

    return json.dumps(d, default=str, ensure_ascii=False)
