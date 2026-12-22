"""Supervisor / Orchestrator.

Routing and cross-agent validation are deterministic functions of the workflow state, so the
workflow is auditable and does not depend on an LLM to decide what runs next. The LangGraph
hub-and-spoke topology (every agent returns to the supervisor) lives in ``app.workflows.graph``.
"""

from typing import Any

from app.agents.schemas import SupervisorValidation, ValidationIssue
from app.agents.base import BaseAgent  # noqa: F401  (documented relationship)

MAX_REGENERATIONS = 2
MAX_AGENT_ATTEMPTS = 3  # 1 try + 2 retries

# Agent keys in execution order and the state field each one fills.
PIPELINE: list[tuple[str, str]] = [
    ("intake", "intake_profile"),
    ("evidence", "evidence_analysis"),
    ("policy", "policy_findings"),
    ("rights", "consumer_rights_findings"),
    ("eligibility", "eligibility_result"),
    ("drafting", "complaint_draft"),
]


# Agents whose inputs are only the intake profile and the facts: they can run at the same time.
# (``rights`` takes the policy result as an optional input but does not read it.)
PARALLEL_GROUP: tuple[str, ...] = ("evidence", "policy", "rights")
_FIELD = dict(PIPELINE)


class SupervisorAgent:
    name = "supervisor"
    title = "Supervisor Agent"
    responsibility = "Coordinate the workflow: route on actual state, validate results, gate on human approval."
    instructions = (
        "Run intake first. If blocking information is missing, pause and ask the user. Then run "
        "evidence, policy, rights, eligibility and drafting in order, skipping nothing that has "
        "not produced a result. Validate the combined results. Never file without explicit user "
        "approval."
    )
    tools: list[str] = ["workflow_state"]

    # --------------------------------------------------------------- routing
    @staticmethod
    def route(state: dict[str, Any]) -> str:
        """Return the next node name for the given state. Pure and deterministic."""
        if state.get("workflow_status") == "failed":
            return "finalize"

        for agent, field in PIPELINE:
            if state.get(field) is None:
                # Blocking info requested after intake, before spending effort on research.
                if agent != "intake" and SupervisorAgent.blocking_missing(state):
                    return "await_info"
                if state.get("attempts", {}).get(agent, 0) >= MAX_AGENT_ATTEMPTS and agent in state.get("failed_agents", []):
                    return "finalize"  # exhausted; the node wrapper already set the status
                return agent

        if state.get("validation_result") is None:
            return "validate"
        approval = state.get("human_approval")
        if approval is None:
            return "await_approval"
        if approval.get("approved") and state.get("submission_details") is None:
            return "filing"
        return "finalize"

    @staticmethod
    def route_many(state: dict[str, Any]) -> list[str]:
        """Like :meth:`route`, but returns every node that may run *now*.

        After intake (with nothing blocking) the independent research agents that have no result yet run together;
        everything else is sequential. The result is never empty. Pure and deterministic.
        """
        first = SupervisorAgent.route(state)
        if first not in PARALLEL_GROUP:
            return [first]
        return [a for a in PARALLEL_GROUP
                if state.get(_FIELD[a]) is None
                and not (state.get("attempts", {}).get(a, 0) >= MAX_AGENT_ATTEMPTS and a in state.get("failed_agents", []))]

    @staticmethod
    def blocking_missing(state: dict[str, Any]) -> list[dict[str, Any]]:
        profile = state.get("intake_profile") or {}
        return [m for m in profile.get("missing_information", []) if m.get("severity") == "blocking"]

    # ------------------------------------------------------------ validation
    @staticmethod
    def validate(state: dict[str, Any]) -> SupervisorValidation:
        issues: list[ValidationIssue] = []

        def add(sev, msg, agent=None):
            issues.append(ValidationIssue(severity=sev, message=msg, agent=agent))

        evidence = state.get("evidence_analysis") or {}
        policy = state.get("policy_findings") or {}
        rights = state.get("consumer_rights_findings") or {}
        draft = state.get("complaint_draft") or {}
        elig = state.get("eligibility_result") or {}

        if evidence.get("overall_strength") in ("none", "low"):
            add("warning", "Evidence is weak or missing. Add proof of purchase and communications.", "evidence")
        for inc in evidence.get("inconsistencies", []):
            if inc.get("severity") in ("warning", "critical"):
                add(inc["severity"], inc["description"], "evidence")
        if not policy.get("findings"):
            add("warning", "No company policy findings were retrieved. Check the policies manually.", "policy")
        if policy.get("is_simulated"):
            add("info", "Policy research is SIMULATED (mock mode); sources are not real.", "policy")
        for f in rights.get("findings", []):
            if not (f.get("source") or {}).get("title"):
                add("critical", f"Legal finding '{f.get('provision')}' has no source.", "rights")
        if rights.get("findings") and any(
            f.get("verification_status") != "verified_source" for f in rights["findings"]
        ):
            add("info", "Legal provisions are unverified pointers and must be checked against the "
                        "official text.", "rights")
        if elig and elig.get("decided_by") != "deterministic_rules":
            add("critical", "Channel was not decided by the rules engine.", "eligibility")
        if elig.get("limitation_status") == "possibly_expired":
            add("warning", "The transaction may be outside the usual limitation period.", "eligibility")

        dv = draft.get("validation") or {}
        if dv.get("status") == "fail":
            add("critical", "The draft failed validation: " + "; ".join(dv.get("warnings", [])[:3]), "drafting")
        elif dv.get("status") == "warn":
            add("warning", "The draft has validation warnings. Review them before approving.", "drafting")

        critical = [i for i in issues if i.severity == "critical"]
        return SupervisorValidation(
            passed=not critical, issues=issues,
            summary=("Ready for your review." if not critical
                     else f"{len(critical)} critical issue(s) found."),
        )
