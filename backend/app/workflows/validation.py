"""State validation for the workflow.

LangGraph state is plain JSON, so after a restart, a code upgrade or a hand-edited checkpoint it could hold anything.
``check_state`` re-validates what the graph is about to act on and returns human-readable problems; the supervisor
fails the run with that message instead of letting a malformed value surface later as an obscure exception.
"""

from datetime import date
from typing import Any

from pydantic import BaseModel, ValidationError

from app.agents.schemas import (
    ComplaintFacts,
    ComplaintProfile,
    ConsumerRightsResearch,
    DraftResult,
    EligibilityResult,
    EvidenceAnalysis,
    PolicyResearch,
)
from app.agents.supervisor import MAX_AGENT_ATTEMPTS

REQUIRED_IDS = ("complaint_id", "user_id", "investigation_id")

# state field -> the Pydantic model its value must satisfy once present
RESULT_MODELS: dict[str, type[BaseModel]] = {
    "intake_profile": ComplaintProfile,
    "evidence_analysis": EvidenceAnalysis,
    "policy_findings": PolicyResearch,
    "consumer_rights_findings": ConsumerRightsResearch,
    "eligibility_result": EligibilityResult,
}


def _first_error(exc: ValidationError) -> str:
    e = exc.errors()[0]
    where = ".".join(str(p) for p in e.get("loc", ()))
    return f"{where}: {e.get('msg', 'invalid')}"


def check_state(state: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    for key in REQUIRED_IDS:
        if not state.get(key) or not isinstance(state[key], str):
            problems.append(f"missing {key}")
    try:
        date.fromisoformat(str(state.get("today")))
    except ValueError:
        problems.append("today is not an ISO date")
    try:
        ComplaintFacts.model_validate(state.get("facts"))
    except ValidationError as exc:
        problems.append(f"facts: {_first_error(exc)}")
    for field, model in RESULT_MODELS.items():
        if state.get(field) is not None:
            try:
                model.model_validate(state[field])
            except ValidationError as exc:
                problems.append(f"{field}: {_first_error(exc)}")
    if state.get("complaint_draft") is not None:
        try:
            DraftResult.model_validate(state["complaint_draft"])
        except ValidationError as exc:
            problems.append(f"complaint_draft: {_first_error(exc)}")
    attempts = state.get("attempts") or {}
    if not all(isinstance(v, int) and 0 <= v <= MAX_AGENT_ATTEMPTS for v in attempts.values()):
        problems.append("attempts out of range")
    return problems


def check_approval_reply(reply: Any) -> list[str]:
    """What the human-approval interrupt must be resumed with."""
    if not isinstance(reply, dict):
        return ["approval reply must be an object"]
    problems = []
    if not isinstance(reply.get("draft_text"), str) or not reply["draft_text"].strip():
        problems.append("approval reply has no draft text")
    if not reply.get("draft_id"):
        problems.append("approval reply has no draft id")
    return problems


def check_info_reply(reply: Any) -> list[str]:
    """What the missing-information interrupt must be resumed with."""
    if not isinstance(reply, dict):
        return ["information reply must be an object"]
    try:
        ComplaintFacts.model_validate(reply.get("facts"))
    except ValidationError as exc:
        return [f"facts: {_first_error(exc)}"]
    return []
